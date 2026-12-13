"""热度：判断"是不是一直压着没吃"，出按品类的补货清单。

三步（每次查询现算，一个派生值都不落库）：
  1. 食材级事实：last_seen（餐照）/ last_bought（入库）
  2. 聚合到品类：cat.last_seen = max(...)，overdue = today - anchor - 补货周期
  3. 出文案：买了没吃 → 品类超期且证据足 → 品类超期但证据不足（存疑）

两个时钟不能省：日历管变质，餐照数管"我有没有资格说你没吃"。
只按日历天算，出差一周回来冰箱里每样东西都会喊"该吃了"，清单立刻变噪音。
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import db
from .categories import PARENTS, VEGETABLE, CategoryMap, category_map
from .conf import Conf, load as load_conf
from .foods import FoodTable, table

WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


@dataclass
class FoodFact:
    food_id: str
    name: str
    category: str
    last_seen: date | None
    last_bought: date | None
    seen_dates: list[date] = field(default_factory=list)
    interval: int | None = None      # 习惯间隔（中位数），样本不足为 None
    base: int = 30                   # 实际用于判定的间隔
    days_since: int | None = None
    risk: bool = False               # 买了之后一直没吃


@dataclass
class CatRow:
    category: str
    days_since: int
    overdue: int
    photos: int
    status: str                       # remind / suspect
    foods: list[FoodFact] = field(default_factory=list)
    risk_food: FoodFact | None = None
    parts: tuple[str, ...] = ()       # 被合并的品类（父级用）

    @property
    def headline(self) -> str:
        return f"{self.category} · {self.days_since} 天没吃"

    @property
    def action(self) -> str:
        return "补一点"

    @property
    def is_parent(self) -> bool:
        return bool(self.parts)


@dataclass
class Report:
    today: date
    rows: list[CatRow] = field(default_factory=list)
    suspects: list[CatRow] = field(default_factory=list)
    snoozed: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)   # 库里存在但成分表查不到的 food_id


def _facts(conn, foods: FoodTable, catmap: CategoryMap, today: date, conf: Conf):
    """食材级事实 + 品类级入库事件。"""
    by_food: dict[str, dict] = {}
    cat_bought: dict[str, date] = {}

    for r in db.events(conn):
        fid = r["food_id"]
        d = date.fromisoformat(r["event_date"])
        if db.is_category_id(fid):
            cat = db.category_of_id(fid)
            if r["kind"] == "bought" and (cat not in cat_bought or d > cat_bought[cat]):
                cat_bought[cat] = d
            continue
        slot = by_food.setdefault(fid, {"seen": [], "bought": None})
        if r["kind"] == "seen":
            slot["seen"].append(d)
        else:
            slot["bought"] = d if slot["bought"] is None else max(slot["bought"], d)

    facts: dict[str, FoodFact] = {}
    unknown: list[str] = []
    for fid, slot in by_food.items():
        food = foods.get(fid)
        if food is None:
            unknown.append(fid)
            continue
        seen = sorted(set(slot["seen"]))
        last_seen = seen[-1] if seen else None
        last_bought = slot["bought"]
        cat = catmap.category_of(food)
        interval = _interval(seen, today, conf)
        base = interval if interval else conf.cycle_of(cat)
        last = last_seen or last_bought
        days_since = (today - last).days if last else None
        risk = bool(last_bought and (last_seen is None or last_bought > last_seen)
                    and last is not None and (today - last).days > base)
        facts[fid] = FoodFact(
            food_id=fid, name=food.core or food.name, category=cat,
            last_seen=last_seen, last_bought=last_bought, seen_dates=seen,
            interval=interval, base=base, days_since=days_since, risk=risk,
        )
    return facts, cat_bought, unknown


def _interval(seen: list[date], today: date, conf: Conf) -> int | None:
    """习惯间隔：相邻出现天数差的中位数。

    用中位数不用均值——一次长假就能把均值拉飞，之后它一直给出错误的"该吃了"。
    样本不足 `min_samples` 个间隔就返回 None，退回品类默认周期。
    """
    horizon = today - timedelta(days=conf.window_days)
    pts = [d for d in seen if d >= horizon]
    gaps = [(b - a).days for a, b in zip(pts, pts[1:]) if (b - a).days > 0]
    if len(gaps) < int(conf.min_samples):
        return None
    return int(round(statistics.median(gaps)))


def _photos(conn, start: date | None, end: date) -> int:
    """证据钟：这段时间里出现过几种「餐次」。

    按 (日期, 餐次) 去重，不是按条目数——一张照片里有十样菜仍是一张照片。
    """
    if start is None:
        row = conn.execute(
            "SELECT COUNT(*) FROM (SELECT DISTINCT event_date, meal FROM food_events WHERE kind='seen' AND event_date<=?)",
            (end.isoformat(),),
        ).fetchone()
        return int(row[0])
    row = conn.execute(
        "SELECT COUNT(*) FROM (SELECT DISTINCT event_date, meal FROM food_events "
        "WHERE kind='seen' AND event_date>? AND event_date<=?)",
        (start.isoformat(), end.isoformat()),
    ).fetchone()
    return int(row[0])


def report(
    conn,
    today: date | None = None,
    *,
    conf: Conf | None = None,
    foods: FoodTable | None = None,
    catmap: CategoryMap | None = None,
) -> Report:
    today = today or date.today()
    conf = conf or load_conf()
    foods = foods or table()
    catmap = catmap or category_map()

    facts, cat_bought, unknown = _facts(conn, foods, catmap, today, conf)
    snoozes = db.snoozes(conn)
    rep = Report(today=today, unknown=unknown)

    grouped: dict[str, list[FoodFact]] = {}
    for f in facts.values():
        grouped.setdefault(f.category, []).append(f)

    for cat in set(grouped) | set(cat_bought):
        until = snoozes.get(cat)
        if until and date.fromisoformat(until) >= today:
            rep.snoozed.append(cat)
            continue

        members = grouped.get(cat, [])
        last_seen = max((f.last_seen for f in members if f.last_seen), default=None)
        boughs = [d for d in [cat_bought.get(cat)] + [f.last_bought for f in members] if d]
        last_bought = max(boughs) if boughs else None
        anchor = max([d for d in (last_seen, last_bought) if d], default=None)
        if anchor is None:
            continue

        # 「买了」给一个完整周期，不再催着买；但食材级"买了没动"照旧，那是另一句话
        overdue = (today - anchor).days - conf.cycle_of(cat)
        photos = _photos(conn, last_seen or anchor, today)
        if overdue <= 0:
            continue

        status = "remind" if photos >= int(conf.min_meal_photos) else "suspect"
        risk = [f for f in members if f.risk]
        risk.sort(key=lambda f: (f.days_since or 0), reverse=True)
        row = CatRow(
            category=cat,
            days_since=(today - (last_seen or anchor)).days,
            overdue=overdue,
            photos=photos,
            status=status,
            foods=sorted(members, key=lambda f: ((today - f.last_seen).days if f.last_seen else 9999), reverse=True),
            risk_food=risk[0] if risk else None,
        )
        # 买了没吃是事实对齐，不依赖证据钟：拍了没拍，它都确实压在那儿
        if risk and status == "suspect":
            row.status = "remind"
        (rep.rows if row.status == "remind" else rep.suspects).append(row)

    rep.rows = _merge_vegetables(rep.rows)
    rep.suspects = _merge_vegetables(rep.suspects)
    rep.rows.sort(key=lambda r: (-r.overdue, 0 if r.risk_food else 1, -r.days_since))
    rep.suspects.sort(key=lambda r: -r.overdue)
    return rep


def _merge_vegetables(rows: list[CatRow]) -> list[CatRow]:
    """绿叶菜和其他鲜蔬都超期 → 合并成「蔬菜」一条。

    父级不是简单相加：只要有一类还在吃，就不能说"蔬菜不足"，
    所以两边都超期才成立；否则原样分开。
    """
    have = {r.category: r for r in rows}
    if not all(c in have for c in VEGETABLE):
        return rows
    a, b = (have[c] for c in VEGETABLE)
    merged = CatRow(
        category="蔬菜",
        days_since=max(a.days_since, b.days_since),
        overdue=max(a.overdue, b.overdue),
        photos=min(a.photos, b.photos),
        status=a.status,
        foods=sorted(a.foods + b.foods, key=lambda f: (-(f.last_seen or date.min).toordinal(), f.name)),
        risk_food=a.risk_food or b.risk_food,
        parts=VEGETABLE,
    )
    return [r for r in rows if r.category not in VEGETABLE] + [merged]


def format_list(rep: Report, max_list: int = 5) -> str:
    """一屏清单：主语是品类，明细折在里面。"""
    lines: list[str] = []
    rows = rep.rows[:max_list]
    if not rows:
        lines.append("该补货   （暂时没有）")
    for r in rows:
        lines.append(f"该补货   {r.headline}  [买了] [还有]")
        if r.risk_food and r.risk_food.last_bought:
            days = max((rep.today - r.risk_food.last_bought).days, 1)
            lines.append(f"         {r.risk_food.name} {days} 天前买的还没动，先吃它")
        else:
            lines.append(f"         {r.action}")
    if rep.suspects:
        lines.append(f"         另有 {len(rep.suspects)} 项存疑（这段时间没怎么拍餐照）")
    return "\n".join(lines)


def details(rep: Report, category: str) -> list[str]:
    """点开品类才看的明细：每样东西上次出现/上次买是什么时候。"""
    for r in rep.rows + rep.suspects:
        if r.category != category:
            continue
        out = []
        for f in r.foods:
            seen = f"{f.last_seen.isoformat()}（{(rep.today - f.last_seen).days} 天前）" if f.last_seen else "从未出现"
            bought = f"｜{f.last_bought.isoformat()} 入库" if f.last_bought else ""
            out.append(f"{f.name}  上次 {seen}{bought}")
        return out
    return []
