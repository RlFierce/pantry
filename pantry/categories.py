"""食材 → 补货品类。

两层：食材级事实（成分表 ID）→ 品类级视图。品类只在这里算，不落库，
所以改口径（换映射、拆品类）不需要迁移历史数据。

映射表在 `data/category_map.csv`，绿叶菜名单在 `data/leafy.txt`，都是独立文件：
调口径只改这两个文件。
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from .foods import Food

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
MAP_FILE = DATA_DIR / "category_map.csv"
LEAFY_FILE = DATA_DIR / "leafy.txt"

# 9 个提醒单位。顺序即「展开后」的展示顺序。
CATEGORIES = ("绿叶菜", "其他鲜蔬", "水果", "肉禽", "水产", "蛋奶豆", "主食粮油", "冷冻", "干货调味")

# 父级只为文案服务：两类都超期时说「蔬菜」，不然一天一个说法
PARENTS = {"蔬菜": ("绿叶菜", "其他鲜蔬")}

# 只有这两类会被「蔬菜」父级合并，别把肉禽也并进去
VEGETABLE = ("绿叶菜", "其他鲜蔬")

# 一级分类默认映射（配置文件缺失时的兜底，与 data/category_map.csv 保持一致）
_DEFAULT_MAP = {
    "蔬菜类及其制品": "其他鲜蔬",
    "菌藻类": "其他鲜蔬",
    "水果类及其制品": "水果",
    "畜肉类及其制品": "肉禽",
    "禽肉类及其制品": "肉禽",
    "鱼虾蟹贝类": "水产",
    "蛋类及其制品": "蛋奶豆",
    "乳类及其制品": "蛋奶豆",
    "干豆类及其制品": "蛋奶豆",
    "谷类及其制品": "主食粮油",
    "薯类淀粉及其制品": "主食粮油",
    "坚果种子类": "干货调味",
    "植物油": "干货调味",
    "动物油脂类": "干货调味",
    "其他类": "干货调味",
}

_DEFAULT_LEAFY = {
    "菠菜", "油菜", "小白菜", "大白菜", "娃娃菜", "生菜", "油麦菜", "芹菜",
    "韭菜", "香菜", "茼蒿", "苋菜", "空心菜", "芥蓝", "菜心", "西兰花", "芥菜",
}

# 二级分类里本身就是叶菜的
_LEAFY_SUBCATS = {"嫩茎叶花菜类", "野生蔬菜类"}


class CategoryMap:
    def __init__(self, mapping: dict[str, str], leafy: set[str], notes: dict[str, str] | None = None):
        self.mapping = mapping
        self.leafy = leafy
        self.notes = notes or {}

    @classmethod
    def load(cls, map_path: str | Path | None = None, leafy_path: str | Path | None = None) -> "CategoryMap":
        mapping, notes = dict(_DEFAULT_MAP), {}
        p = Path(map_path) if map_path else MAP_FILE
        if p.exists():
            # 文件头带注释说明口径，DictReader 会把注释当表头，先滤掉
            body = "\n".join(
                ln for ln in p.read_text(encoding="utf-8-sig").splitlines() if not ln.lstrip().startswith("#")
            )
            for row in csv.DictReader(io.StringIO(body)):
                    cat = (row.get("一级分类") or "").strip()
                    to = (row.get("品类") or "").strip()
                    if not cat or to not in CATEGORIES:
                        continue
                    mapping[cat] = to
                    notes[cat] = (row.get("说明") or "").strip()

        leafy = set(_DEFAULT_LEAFY)
        lp = Path(leafy_path) if leafy_path else LEAFY_FILE
        if lp.exists():
            names = {ln.strip() for ln in lp.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")}
            if names:
                leafy = names
        return cls(mapping, leafy, notes)

    def category_of(self, food: Food) -> str:
        """落到 9 个品类之一。

        三条规则按顺序判：
        1. 蔬果菌藻里的加工品（脱水/干/罐头/酱/腌）→ 干货调味。鲜白菜 20 kcal、
           脱水白菜 305 kcal，品类也从绿叶菜变干货，混为一谈会让"绿叶菜没吃"永远不成立。
           只对蔬果生效——小麦粉名字里也有"粉"，但它就是主食，降级就错了。
        2. 叶菜（二级分类或名单）→ 绿叶菜。必须单独一类，否则"天天土豆"会把
           "从不吃绿叶菜"平均掉。
        3. 其余按一级分类查表；薯类二级「薯类」归鲜蔬（菜市场一起买）。
        """
        if food.processed and food.category in ("蔬菜类及其制品", "菌藻类", "水果类及其制品"):
            return "干货调味"
        # 只有「蔬菜类及其制品」内部再拆绿叶菜；菌藻类跟着映射表走，
        # 这样把菌藻改到哪个品类只需改文件，不用动代码
        if food.category == "蔬菜类及其制品":
            if food.subcategory in _LEAFY_SUBCATS or food.core in self.leafy:
                return "绿叶菜"
            return self.mapping.get(food.category, "其他鲜蔬")
        if food.category == "薯类淀粉及其制品":
            return "其他鲜蔬" if food.subcategory == "薯类" else "主食粮油"
        return self.mapping.get(food.category, "干货调味")


_CACHE: CategoryMap | None = None


def category_map() -> CategoryMap:
    global _CACHE
    if _CACHE is None:
        _CACHE = CategoryMap.load()
    return _CACHE


def reset_cache() -> None:
    """测试用：改完配置文件后重新加载。"""
    global _CACHE
    _CACHE = None
