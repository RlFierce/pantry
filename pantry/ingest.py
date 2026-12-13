"""把契约事件落成事实。

两处输入：`kind=meal`（餐照条目）、`kind=material_in`（小票或"买了三斤西红柿"）。
职责只有一件事：**把食材名落到成分表 ID，然后记一条事件**。
落不到的不记——血肠、玉米饼、宫保鸡丁这类成分表里没有的东西，
宁可漏一条，也不要硬塞进某个品类。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from . import db
from .categories import CategoryMap, category_map
from .foods import FoodTable, table


@dataclass
class IngestResult:
    recorded: list[tuple[str, str, str]] = field(default_factory=list)  # (food_id, 名字, 品类)
    skipped: list[str] = field(default_factory=list)                    # 落不到成分表的
    repeated: int = 0                                                   # 幂等：已经记过的

    @property
    def ok(self) -> bool:
        return bool(self.recorded)


def _resolve(name: str, foods: FoodTable):
    return foods.resolve(name)


def record_meal(
    conn,
    items: list[dict],
    occurred_at: date | str,
    *,
    request_id: str = "",
    meal: str = "",
    foods: FoodTable | None = None,
    catmap: CategoryMap | None = None,
) -> IngestResult:
    """一张餐照的条目 → seen 事件。同一餐同一食材只记一次。"""
    foods = foods or table()
    catmap = catmap or category_map()
    res = IngestResult()
    seen_here: set[str] = set()

    for it in items:
        name = (it.get("name") or "").strip()
        if not name:
            continue
        food = _resolve(name, foods)
        if food is None:
            res.skipped.append(name)
            continue
        if food.code in seen_here:
            continue
        seen_here.add(food.code)
        inserted = db.add_event(conn, food.code, occurred_at, kind="seen", meal=meal, request_id=request_id)
        if inserted:
            res.recorded.append((food.code, food.name, catmap.category_of(food)))
        else:
            res.repeated += 1
    return res


def record_purchase(
    conn,
    items: list[dict],
    occurred_at: date | str,
    *,
    request_id: str = "",
    foods: FoodTable | None = None,
    catmap: CategoryMap | None = None,
) -> IngestResult:
    """小票 / "买了三斤西红柿" → bought 事件。

    `qty` 只存下来备查（"上次买了多少"），**不参与任何判定**：
    还剩多少要减掉每餐吃掉的量，而每餐吃多少只能估，那就又回到不可靠了。
    """
    foods = foods or table()
    catmap = catmap or category_map()
    res = IngestResult()
    for it in items:
        name = (it.get("name") or "").strip()
        if not name:
            continue
        food = _resolve(name, foods)
        if food is None:
            res.skipped.append(name)
            continue
        qty = it.get("qty") or 0
        try:
            qty = float(qty)
        except (TypeError, ValueError):
            qty = 0.0
        inserted = db.add_event(
            conn, food.code, occurred_at, kind="bought",
            qty=qty, unit=(it.get("unit") or ""), request_id=request_id,
        )
        if inserted:
            res.recorded.append((food.code, food.name, catmap.category_of(food)))
        else:
            res.repeated += 1
    return res


def mark_bought_category(conn, category: str, day: date | str) -> bool:
    """人点了「买了」：记一次品类级入库。

    为什么是品类级：他说"买了绿叶菜"，菠菜还是油菜并不知道。记到某个具体食材上，
    那个食材的 last_bought 就是编的。
    """
    return db.add_event(conn, db.cat_food_id(category), day, kind="bought")


def mark_still_have(conn, category: str, day: date, snooze_days: int) -> str:
    """人点了「还有」：收起这个品类，不是收起某个食材——清单本来就按品类出。"""
    until = date.fromordinal(day.toordinal() + snooze_days)
    db.snooze(conn, category, until, reason="人点了还在")
    return until.isoformat()
