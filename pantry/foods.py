"""食物主数据：成分表读取 + 名字解析。

**与卡路里登记模块共用同一份事实**（成分表 CSV 与"食材叫什么"），但不互相调用代码：
两个系统在架构上并列，各自读同一份表。所以这里有一份精简的加载与解析，
只做物资管理需要的事——拿到 `food_id`（成分表编号）和它的分类，
不碰热量、不碰份量、不碰烹调油。

CSV 与 `~/Developer/calorie-tracker/data/food_composition_full.csv` 同源，
sha256 记录在 `data/source.txt`，替换需两边同步（tests/test_foods.py 会校验）。
"""

from __future__ import annotations

import csv
import difflib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_CSV = DATA_DIR / "food_composition_full.csv"
# 口语名 → 成分表里的正式名。成分表里"大米"只有"淀粉（大米）"，"面粉"一条都没有，
# 不补这层，最常吃的两样主食就会落到干货调味里去。改口径只改这个文件。
ALIAS_FILE = DATA_DIR / "alias.txt"

# 带这些字的条目是加工品：匹配时不能顶替鲜货
# （「白菜（脱水）」305 kcal vs 鲜白菜 20 kcal，差 15 倍，品类也从绿叶菜变干货）
_SUFFIX_NOUNS = ("肉", "片", "块", "丝", "丁", "末", "段", "条", "粒", "仁", "碎")

PROCESSED_WORDS = ("脱水", "干", "罐头", "酱", "腌", "粉", "脯", "蜜饯")

# 成菜做法。不优先这些条目，否则"土豆"会落到「马铃薯（烤）」——
# 名字最短，但那已经是一道菜了，不是买回来的那样东西。
COOKED_WORDS = ("烤", "蒸", "煮", "炒", "炸", "炖", "煎", "红烧", "卤")

# 同一条目多个候选时的倾向：代表值优先，名字短优先
_FRESH = ("鲜", "生")


@dataclass
class Food:
    code: str
    name: str
    core: str
    aliases: tuple[str, ...]
    category: str          # 一级分类
    subcategory: str       # 二级分类
    processed: bool = False  # 名字里带加工词

    @property
    def label(self) -> str:
        return self.subcategory or self.category


def split_name(raw: str) -> tuple[str, tuple[str, ...]]:
    """「马铃薯［土豆、洋芋］」→（马铃薯, (土豆, 洋芋)）。

    成分表用全角括号带别名，也有一对圆括号。别名必须提出来，
    否则"土豆"永远查不到"马铃薯"。
    """
    s = (raw or "").strip()
    if not s:
        return "", ()
    core, aliases = s, []
    for left, right in (("［", "］"), ("（", "）"), ("(", ")")):
        if left in core and right in core:
            i, j = core.find(left), core.rfind(right)
            if 0 < i < j:
                inner = core[i + 1:j]
                core = (core[:i] + core[j + 1:]).strip()
                aliases.extend(x.strip() for x in inner.replace("，", "、").replace(",", "、").split("、"))
    seen: list[str] = []
    for a in aliases:
        if a and a != core and a not in seen:
            seen.append(a)
    return core or s, tuple(seen)


def is_processed(name: str, core: str = "") -> bool:
    text = f"{name}{core}"
    return any(w in text for w in PROCESSED_WORDS)


class FoodTable:
    def __init__(self, foods: list[Food], alias: dict[str, str] | None = None):
        self.foods = foods
        self.by_code = {f.code: f for f in foods}
        self.alias = alias or {}
        self._by_name: dict[str, list[Food]] = {}
        for f in foods:
            for key in (f.name, f.core, *f.aliases):
                self._by_name.setdefault(key.strip(), []).append(f)
        self._keys = list(self._by_name)

    def __len__(self) -> int:
        return len(self.foods)

    @classmethod
    def load(cls, path: str | Path | None = None) -> "FoodTable":
        p = Path(path) if path else DEFAULT_CSV
        with open(p, encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        foods: list[Food] = []
        for r in rows:
            raw = (r.get("foodName") or "").strip()
            if not raw:
                continue
            core, aliases = split_name(raw)
            cat_full = (r.get("category") or "").strip()
            cat, _, sub = cat_full.partition("-")
            foods.append(
                Food(
                    code=(r.get("foodCode") or "").strip(),
                    name=raw,
                    core=core,
                    aliases=aliases,
                    category=cat,
                    subcategory=sub or cat,
                    processed=is_processed(raw, core),
                )
            )
        return cls(foods, _load_alias())

    def get(self, code: str) -> Food | None:
        return self.by_code.get(code)

    def resolve(self, query: str) -> Food | None:
        """名字 → 成分表条目。找不到就返回 None。

        **找不到不猜**：落不到成分表的食材（血肠、玉米饼、宫保鸡丁）不进热度，
        宁可漏一条，也不要硬塞进某个品类——错一次，整张清单就没人信了。
        """
        q = (query or "").strip()
        if not q:
            return None
        # 口语名先翻译："大米"在成分表里只有"淀粉（大米）"，"面粉"一条都没有
        q = self.alias.get(q, q)

        # 人说"干香菇"，那就是干货，别再往下找鲜的
        want_processed = is_processed(q)
        if want_processed:
            hits = self._exact(q)
            if hits:
                return self._pick(hits, q)

        # 加工品只作兜底：说"白菜"时精确命中「白菜（脱水）」，而那已经是干货了。
        # 先把加工品压到最后，能落到鲜货就落鲜货。
        fallback: Food | None = None
        variants = [q, q.replace(" ", "")]
        if not want_processed:
            # 去掉括号主名：「米饭（蒸）」→ 米饭。但"干香菇"不能去，
            # 去掉之后"干"就没了，会落回鲜香菇
            variants.append(split_name(q)[0])
        for cand in variants:
            if not cand:
                continue
            hits = self._exact(cand)
            if not hits:
                continue
            fresh = [f for f in hits if not f.processed]
            if fresh:
                return self._pick(fresh, cand)
            fallback = fallback or self._pick(hits, cand)

        # 后缀剥离：模型爱给本体加名词后缀（「榴莲肉」「香肠片」「土豆块」）。
        # 只剥固定几个后缀、且剥完必须精确命中——不能做「包含即匹配」，
        # 否则「玉米饼」会落到「玉米（鲜）」，「干香菇」会落回鲜香菇。
        if not want_processed:
            for suf in _SUFFIX_NOUNS:
                if q.endswith(suf) and len(q) > len(suf) + 1:
                    hits = self._exact(q[: -len(suf)])
                    fresh = [f for f in hits if not f.processed]
                    if fresh:
                        return self._pick(fresh, q)

        # 子串：牛奶 → 纯牛奶，鸡胸 → 鸡胸脯肉
        if len(q) >= 2:
            keys = [k for k in self._keys if q in k]
            if keys:
                cands = [f for k in keys for f in self._by_name[k]]
                picked = self._pick(cands, q, allow_processed=want_processed)
                if picked is not None:
                    return picked

        # 拼写近似：只认很接近的（cutoff 0.82），免得"猪肉"匹配到"猪油"
        close = difflib.get_close_matches(q, self._keys, n=5, cutoff=0.82)
        if close:
            cands = [f for k in close for f in self._by_name[k]]
            picked = self._pick(cands, q, allow_processed=want_processed)
            if picked is not None:
                return picked
        return fallback

    def _exact(self, key: str) -> list[Food]:
        return list({f.code: f for f in self._by_name.get(key, [])}.values())

    def _pick(self, hits: list[Food], query: str, *, allow_processed: bool = True) -> Food | None:
        cands = [f for f in hits if f.code]
        if not allow_processed:
            fresh = [f for f in cands if not f.processed]
            cands = fresh or []
        if not cands:
            return None
        # 唯一命中且是加工品：能用（人说的就是"干香菇"），但调用方看 processed 字段
        cooked = any(w in query for w in COOKED_WORDS)
        cands.sort(key=lambda f: (
            -("代表值" in f.name),
            -any(w in f.name for w in _FRESH),
            0 if cooked or not any(w in f.name for w in COOKED_WORDS) else 1,
            f.processed,
            len(f.name),
            f.code,
        ))
        return cands[0]


@lru_cache(maxsize=1)
def table(path: str | None = None) -> FoodTable:
    return FoodTable.load(path)


def _load_alias(path: str | Path | None = None) -> dict[str, str]:
    """`data/alias.txt`：每行「口语名,成分表名」，# 开头为注释。"""
    p = Path(path) if path else ALIAS_FILE
    if not p.exists():
        return {}
    out: dict[str, str] = {}
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or "," not in line:
            continue
        k, _, v = line.partition(",")
        if k.strip() and v.strip():
            out[k.strip()] = v.strip()
    return out
