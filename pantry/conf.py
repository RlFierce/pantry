"""参数：`material.conf`。

放配置文件的理由：阈值一定要调（1.5 倍、默认周期），但不该让人在界面上改——
调参数需要判断力。配置文件缺失时用代码里的默认值，**不因为缺配置就报错**：
这是提醒功能，不是记账，宁可少提醒也不要让整条链挂掉。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_CONF = DATA_DIR / "material.conf"

DEFAULT_CYCLE = {
    "绿叶菜": 5,
    "其他鲜蔬": 8,
    "水果": 10,
    "肉禽": 12,
    "水产": 20,
    "蛋奶豆": 10,
    "主食粮油": 30,
    "冷冻": 45,
    "干货调味": 60,
}

# 这几个是"个数/天数"，读出来必须是整数（切片、range 直接用）
INT_KEYS = {"min_meal_photos", "min_samples", "window_days", "max_list", "snooze_days"}

DEFAULTS = {
    "min_meal_photos": 3,   # 证据钟：期间至少拍了几张餐照
    "min_samples": 3,       # 食材习惯间隔最少样本，不足退品类默认
    "window_days": 180,     # 算习惯间隔回看多少天
    "max_list": 5,          # 清单最多几条
    "snooze_days": 7,       # 点「还有」收起几天
    "ratio_threshold": 1.5, # 食材级逾期倍数（只影响明细排序与"买了没吃"）
}


@dataclass
class Conf:
    cycle: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_CYCLE))
    values: dict[str, float] = field(default_factory=lambda: dict(DEFAULTS))
    source: str = "defaults"

    def __getattr__(self, name: str):
        try:
            v = self.values[name]
        except KeyError as exc:
            raise AttributeError(name) from exc
        return int(v) if name in INT_KEYS else v

    def cycle_of(self, category: str) -> int:
        return int(self.cycle.get(category, 60))


def load(path: str | Path | None = None) -> Conf:
    p = Path(path) if path else Path(os.environ.get("PANTRY_CONF") or DEFAULT_CONF)
    conf = Conf()
    if not p.exists():
        return conf
    conf.source = str(p)
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].replace("＝", "=").strip()
        if not line or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip()
        if key.startswith("cycle."):
            cat = key.split(".", 1)[1]
            try:
                conf.cycle[cat] = int(float(val))
            except ValueError:
                continue
        elif key in DEFAULTS:
            try:
                conf.values[key] = float(val)
            except ValueError:
                continue
    return conf


def dump(conf: Conf) -> str:
    lines = ["# 物资管理参数（改完不用改代码，重启生效）", ""]
    for k, v in DEFAULTS.items():
        lines.append(f"{k} = {int(v) if float(v).is_integer() else v}")
    lines += ["", "# 补货周期（天）：超期才开始算"]
    for cat, v in conf.cycle.items():
        lines.append(f"cycle.{cat} = {v}")
    return "\n".join(lines) + "\n"
