from datetime import date, timedelta

from pantry import db, heat, ingest

TODAY = date(2026, 12, 13)


def d(offset: int) -> date:
    return TODAY - timedelta(days=offset)


def meal(conn, names, offset, name="晚餐"):
    return ingest.record_meal(conn, [{"name": n} for n in names], d(offset), meal=name)


def buy(conn, names, offset, qty=1.0):
    return ingest.record_purchase(conn, [{"name": n, "qty": qty, "unit": "kg"} for n in names], d(offset))


def rep(conn):
    return heat.report(conn, TODAY)


# —— 基础：刚吃完的东西不该出现在清单里 ——

def test_all_just_eaten_no_list(conn):
    meal(conn, ["菠菜", "猪肉", "米饭"], 0)
    r = rep(conn)
    assert r.rows == [] and r.suspects == []


def test_no_data_no_list(conn):
    assert rep(conn).rows == []


# —— 双时钟：日历够了但证据不足，只标存疑 ——

def test_overdue_with_enough_photos_reminds(conn):
    meal(conn, ["菠菜"], 20)
    for off in (15, 10, 5):
        meal(conn, ["猪肉"], off)          # 三次不同的餐照 = 证据够
    r = rep(conn)
    assert [x.category for x in r.rows] == ["绿叶菜"]
    row = r.rows[0]
    assert row.days_since == 20
    assert row.overdue == 20 - 5          # 绿叶菜周期 5 天
    assert "绿叶菜 · 20 天没吃" in row.headline


def test_overdue_without_evidence_only_suspect(conn):
    """出差一周只有这一张餐照：不敢说你没吃，只敢标存疑。"""
    meal(conn, ["菠菜"], 20)
    meal(conn, ["猪肉"], 10)
    r = rep(conn)
    assert r.rows == []
    assert [x.category for x in r.suspects] == ["绿叶菜"]
    assert "存疑" in heat.format_list(r)


# —— 入库信号：买了没吃是最值钱的一句 ——

def test_bought_not_eaten_speaks_first(conn):
    buy(conn, ["菠菜"], 8)
    for off in (15, 10, 5):
        meal(conn, ["猪肉"], off)
    r = rep(conn)
    assert r.rows, "买了 8 天没动，应当提醒"
    row = r.rows[0]
    assert row.category == "绿叶菜"
    assert row.risk_food is not None and row.risk_food.name.startswith("菠菜")
    text = heat.format_list(r)
    assert "8 天前买的还没动，先吃它" in text


def test_bought_not_eaten_beats_missing_evidence(conn):
    """它是两个事实对齐，不依赖证据钟：拍了没拍，东西都确实压在那儿。"""
    buy(conn, ["菠菜"], 8)
    meal(conn, ["猪肉"], 3)               # 只有 1 张餐照
    r = rep(conn)
    assert [x.category for x in r.rows] == ["绿叶菜"]


def test_bought_and_eaten_is_normal(conn):
    buy(conn, ["菠菜"], 8)
    meal(conn, ["菠菜"], 2)
    r = rep(conn)
    assert r.rows == []


def test_quantity_never_affects_judgement(tmp_path):
    """买 5 斤还是半斤，判定必须一模一样——数量只用来展示。"""
    out = []
    for qty in (5.0, 0.2):
        c = db.connect(tmp_path / f"{qty}.db")
        meal(c, ["菠菜"], 20)
        for off in (15, 10, 5):
            meal(c, ["猪肉"], off)
        buy(c, ["菠菜"], 8, qty=qty)
        out.append([(x.category, x.overdue, bool(x.risk_food)) for x in rep(c).rows])
        c.close()
    assert out[0] == out[1]
    assert out[0], "买了没吃，两次都该报出来"


def test_buying_resets_the_category_clock(conn):
    """点了「买了」，就别再催着买；但食材级"买了没动"是另一句话。"""
    meal(conn, ["菠菜"], 20)
    for off in (15, 10, 5):
        meal(conn, ["猪肉"], off)
    assert rep(conn).rows

    ingest.mark_bought_category(conn, "绿叶菜", d(1))
    assert rep(conn).rows == []


# —— 品类：绿叶菜不能被土豆救掉；两类都超期才合并成「蔬菜」 ——

def test_potato_does_not_rescue_leafy_greens(conn):
    meal(conn, ["菠菜"], 20)
    for off in (10, 5, 1):
        meal(conn, ["土豆"], off)
    r = rep(conn)
    assert [x.category for x in r.rows] == ["绿叶菜"], "其他鲜蔬还在吃，不代表绿叶菜吃了"


def test_both_vegetables_overdue_merge_into_parent(conn):
    meal(conn, ["菠菜"], 20)
    meal(conn, ["土豆"], 12)
    for off in (8, 5, 3):
        meal(conn, ["猪肉"], off)
    rows = rep(conn).rows
    assert [x.category for x in rows] == ["蔬菜"]
    assert rows[0].is_parent and rows[0].parts == ("绿叶菜", "其他鲜蔬")
    assert rows[0].days_since == 20       # 取更久的那一类


def test_leafy_alone_when_other_veg_is_fine(conn):
    meal(conn, ["菠菜"], 20)
    meal(conn, ["土豆"], 2)
    meal(conn, ["黄瓜"], 1)
    for off in (8, 5, 3):
        meal(conn, ["猪肉"], off)
    assert [x.category for x in rep(conn).rows] == ["绿叶菜"]


# —— 「还有」：收起的是品类 ——

def test_snooze_hides_category(conn):
    meal(conn, ["菠菜"], 20)
    for off in (15, 10, 5):
        meal(conn, ["猪肉"], off)
    ingest.mark_still_have(conn, "绿叶菜", TODAY, 7)
    r = rep(conn)
    assert r.rows == []
    assert "绿叶菜" in r.snoozed


def test_snooze_expires(conn):
    meal(conn, ["菠菜"], 20)
    for off in (15, 10, 5):
        meal(conn, ["猪肉"], off)
    ingest.mark_still_have(conn, "绿叶菜", d(10), 7)
    assert rep(conn).rows, "收起 7 天早过了，应当重新出现"


# —— 落不到成分表的不记 ——

def test_unresolvable_items_are_skipped(conn):
    res = meal(conn, ["血肠", "玉米饼", "宫保鸡丁"], 1)
    assert res.recorded == []
    assert len(res.skipped) == 3
    assert rep(conn).rows == []


def test_unknown_food_id_is_reported_not_crashing(conn):
    db.add_event(conn, "999999", d(3), kind="seen", meal="晚餐")
    r = rep(conn)
    assert "999999" in r.unknown


# —— 幂等与明细 ——

def test_same_meal_twice_is_idempotent(conn):
    first = meal(conn, ["菠菜"], 2)
    second = meal(conn, ["菠菜"], 2)
    assert len(first.recorded) == 1
    assert second.repeated == 1
    assert len(db.events(conn)) == 1


def test_same_food_twice_in_one_meal_counts_once(conn):
    res = ingest.record_meal(
        conn,
        [{"name": "菠菜"}, {"name": "菠菜（鲜）"}],
        d(1), meal="晚餐",
    )
    assert len(res.recorded) == 1


def test_median_interval_used_for_detail(conn):
    """习惯间隔取中位数：一次长假不该把间隔拉飞。"""
    for off in (50, 40, 30, 20):          # 三次间隔都是 10 天
        meal(conn, ["菠菜"], off)
    for off in (8, 5, 3):
        meal(conn, ["猪肉"], off)          # 凑够证据钟
    fact = next(f for f in rep(conn).rows[0].foods if f.name.startswith("菠菜"))
    assert fact.interval == 10
    assert fact.base == 10, "有样本就用习惯间隔，不该再用品类周期 5 天"


def test_details_show_last_seen(conn):
    meal(conn, ["菠菜"], 20)
    for off in (15, 10, 5):
        meal(conn, ["猪肉"], off)
    lines = heat.details(rep(conn), "绿叶菜")
    assert lines and "20 天前" in lines[0]
