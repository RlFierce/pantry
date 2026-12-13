"""命令行：看一眼清单、补一条事件。调试用，正式入口在录入端。"""

from __future__ import annotations

import argparse
import json
from datetime import date

from . import db, heat, ingest
from .conf import load as load_conf
from .conf import dump


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pantry")
    ap.add_argument("--db", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="打印补货清单")
    p_list.add_argument("--today", default=None)
    p_list.add_argument("--detail", default=None, help="展开某个品类的明细")

    p_meal = sub.add_parser("meal", help="记一次餐照条目")
    p_meal.add_argument("--entries", required=True, help="JSON 数组：[{name, ...}]")
    p_meal.add_argument("--date", default=None)
    p_meal.add_argument("--meal", default="")

    p_buy = sub.add_parser("buy", help="记一次入库")
    p_buy.add_argument("--items", required=True, help="JSON 数组：[{name, qty, unit}]")
    p_buy.add_argument("--date", default=None)

    sub.add_parser("conf", help="打印生效参数")

    args = ap.parse_args(argv)
    conn = db.connect(args.db)
    today = date.fromisoformat(getattr(args, "today", None) or date.today().isoformat())

    if args.cmd == "list":
        rep = heat.report(conn, today)
        print(heat.format_list(rep, load_conf().max_list))
        if args.detail:
            for line in heat.details(rep, args.detail):
                print("   " + line)
        return 0

    if args.cmd == "conf":
        print(dump(load_conf()))
        return 0

    if args.cmd == "meal":
        res = ingest.record_meal(conn, json.loads(args.entries), getattr(args, "date", None) or today.isoformat(), meal=getattr(args, "meal", ""))
        print(f"记下 {len(res.recorded)} 条；落不到成分表 {res.skipped or '无'}")
        return 0

    if args.cmd == "buy":
        res = ingest.record_purchase(conn, json.loads(args.items), getattr(args, "date", None) or today.isoformat())
        print(f"记下 {len(res.recorded)} 条；落不到成分表 {res.skipped or '无'}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
