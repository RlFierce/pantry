"""回放：用那 4 张餐照的数据跑三个场景，看清单长什么样。

识别环节不是真模型（本机没有 key），条目是照 `vision` prompt 的规则人工填的；
从契约条目往后——落成分表、品类聚合、双时钟判定——全是真代码。

跑法：
    cd ~/Developer/pantry && .venv/bin/python scripts/replay.py
"""

from __future__ import annotations

import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from pantry import db, heat, ingest  # noqa: E402
from pantry.conf import load as load_conf  # noqa: E402

TODAY = date(2026, 12, 13)


def d(offset: int) -> date:
    return TODAY - timedelta(days=offset)


# —— 四张照片的识别结果（dish/name，不含克数与热量：热度不用那个） ——
PHOTOS = {
    "图1 蟹+粥+凉拌白菜+花卷": ["大闸蟹", "小米粥", "大白菜", "花卷"],
    "图2 鱼+豆芽+青豆炒蛋+玉米汤+杂粮饭": ["鲈鱼", "绿豆芽", "毛豆", "鸡蛋", "玉米", "黑米"],
    "图3 盒装榴莲": ["榴莲"],
    "图4 铁锅炖+贴饼子": ["猪肉", "血肠", "粉条", "土豆", "豆角", "玉米饼"],
}


def show(title: str, conn, note: str = "") -> None:
    rep = heat.report(conn, TODAY)
    conf = load_conf()
    bar = "=" * 74
    print(f"\n{bar}\n{title}")
    if note:
        print(note)
    print("-" * 74)
    print(heat.format_list(rep, conf.max_list))
    if rep.suspects:
        for row in rep.suspects:
            print(f"         存疑：{row.category} {row.days_since} 天没出现（期间餐照 {row.photos} 张）")
    if rep.snoozed:
        print(f"         已收起：{'、'.join(rep.snoozed)}")
    if rep.unknown:
        print(f"         成分表查不到的 ID：{rep.unknown}")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="pantry-replay-"))

    # 场景 A：四张照片都是今天吃的
    conn = db.connect(tmp / "a.db")
    for name, items in PHOTOS.items():
        res = ingest.record_meal(conn, [{"name": n} for n in items], d(0), meal="晚餐", request_id=name)
        if res.skipped:
            print(f"  · {name}：落不到成分表 {res.skipped}（不记，不猜）")
    show("场景 A · 刚吃完（四张照片都记在今天）", conn, "预期：清单为空——刚吃过的东西不该催你买")
    conn.close()

    # 场景 B：压着没吃。白菜 12 天没出现；菠菜 8 天前买了没动
    conn = db.connect(tmp / "b.db")
    ingest.record_meal(conn, [{"name": n} for n in PHOTOS["图1 蟹+粥+凉拌白菜+花卷"]], d(12), meal="晚餐")
    ingest.record_purchase(conn, [{"name": "菠菜", "qty": 0.5, "unit": "kg"}], d(8))
    for off, dish in ((6, "猪肉"), (4, "土豆"), (2, "鸡蛋")):
        ingest.record_meal(conn, [{"name": dish}], d(off), meal="晚餐")
    show(
        "场景 B · 压着没吃（白菜 12 天没上桌，菠菜 8 天前买的还没动）",
        conn,
        "预期：绿叶菜报警，且第一句是「菠菜 8 天前买的还没动」——这句不靠推断，是两个事实对齐",
    )
    print("\n  明细（点开品类才看）：")
    for line in heat.details(heat.report(conn, TODAY), "绿叶菜"):
        print("    " + line)
    conn.close()

    # 场景 C：漏拍。同样的白菜，但这段时间只拍了一张餐照
    conn = db.connect(tmp / "c.db")
    ingest.record_meal(conn, [{"name": n} for n in PHOTOS["图1 蟹+粥+凉拌白菜+花卷"]], d(12), meal="晚餐")
    ingest.record_meal(conn, [{"name": "猪肉"}], d(3), meal="晚餐")
    show(
        "场景 C · 漏拍（白菜 12 天没出现，但这段时间只拍了一张）",
        conn,
        "预期：只标存疑、不进清单——没有证据就别喊狼来了",
    )
    conn.close()

    print(f"\n临时库：{tmp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
