"""库表：只落原料，不落结论。

`food_events` 存两条时间轴（餐照出现 / 入库），`category_snooze` 存人按过「还有」。
超期天数、品类 last_seen、清单**一列都没有**——参数一调，落库的结论就全错了。
"""

from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_DB = DATA_DIR / "pantry.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS food_events (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  food_id     TEXT NOT NULL,
  kind        TEXT NOT NULL DEFAULT 'seen',
  event_date  TEXT NOT NULL,
  meal        TEXT DEFAULT '',
  qty         REAL DEFAULT 0,
  unit        TEXT DEFAULT '',
  request_id  TEXT DEFAULT '',
  created_at  TEXT DEFAULT '',
  UNIQUE(food_id, kind, event_date, meal)
);
CREATE INDEX IF NOT EXISTS idx_food_events_date ON food_events(event_date);
CREATE INDEX IF NOT EXISTS idx_food_events_food ON food_events(food_id, kind);

CREATE TABLE IF NOT EXISTS category_snooze (
  category    TEXT PRIMARY KEY,
  until_date  TEXT NOT NULL,
  reason      TEXT DEFAULT ''
);
"""

# 品类级入库事件用合成 ID：人点「买了绿叶菜」时并不知道买了菠菜还是油菜，
# 硬绑到某个食材会把该食材的 last_bought 写错。前缀 # 表示"不是成分表条目"。
CAT_PREFIX = "#cat:"


def cat_food_id(category: str) -> str:
    return f"{CAT_PREFIX}{category}"


def is_category_id(food_id: str) -> bool:
    return food_id.startswith(CAT_PREFIX)


def category_of_id(food_id: str) -> str:
    return food_id[len(CAT_PREFIX):]


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    p = Path(path) if path else Path(os.environ.get("PANTRY_DB") or DEFAULT_DB)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


# —— 写入：幂等，重复插静默忽略（同一张照片重传不该变成两次出现） ——
def add_event(
    conn: sqlite3.Connection,
    food_id: str,
    event_date: date | str,
    *,
    kind: str = "seen",
    meal: str = "",
    qty: float = 0.0,
    unit: str = "",
    request_id: str = "",
) -> bool:
    d = event_date.isoformat() if isinstance(event_date, date) else str(event_date)
    cur = conn.execute(
        """INSERT OR IGNORE INTO food_events(food_id,kind,event_date,meal,qty,unit,request_id,created_at)
           VALUES(?,?,?,?,?,?,?,?)""",
        (food_id, kind, d, meal, qty, unit, request_id, datetime.now().isoformat(timespec="seconds")),
    )
    conn.commit()
    return cur.rowcount > 0


def snooze(conn: sqlite3.Connection, category: str, until: date | str, reason: str = "") -> None:
    d = until.isoformat() if isinstance(until, date) else str(until)
    conn.execute(
        "INSERT INTO category_snooze(category,until_date,reason) VALUES(?,?,?) "
        "ON CONFLICT(category) DO UPDATE SET until_date=excluded.until_date, reason=excluded.reason",
        (category, d, reason),
    )
    conn.commit()


def events(conn: sqlite3.Connection, kind: str | None = None) -> list[sqlite3.Row]:
    if kind:
        return list(conn.execute("SELECT * FROM food_events WHERE kind=? ORDER BY event_date", (kind,)))
    return list(conn.execute("SELECT * FROM food_events ORDER BY event_date"))


def snoozes(conn: sqlite3.Connection) -> dict[str, str]:
    return {r["category"]: r["until_date"] for r in conn.execute("SELECT * FROM category_snooze")}
