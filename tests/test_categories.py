from pathlib import Path

from pantry.categories import CATEGORIES, CategoryMap, category_map
from pantry.foods import table


def cat_of(name: str) -> str:
    t = table()
    food = t.resolve(name)
    assert food is not None, name
    return category_map().category_of(food)


def test_map_covers_nine_units():
    assert len(CATEGORIES) == 9
    assert "蔬菜" not in CATEGORIES  # 父级不是提醒单位


def test_basic_categories():
    assert cat_of("菠菜") == "绿叶菜"
    assert cat_of("西兰花") == "绿叶菜"
    assert cat_of("土豆") == "其他鲜蔬"     # 菜市场跟青菜一起买
    assert cat_of("香菇") == "其他鲜蔬"
    assert cat_of("猪肉") == "肉禽"
    assert cat_of("鲈鱼") == "水产"
    assert cat_of("牛奶") == "蛋奶豆"
    assert cat_of("豆腐") == "蛋奶豆"
    assert cat_of("大米") == "主食粮油"
    assert cat_of("面粉") == "主食粮油"
    assert cat_of("榴莲") == "水果"


def test_leafy_must_not_be_other_vegetable():
    """天天土豆不该把「从不吃绿叶菜」平均掉，所以绿叶菜必须自己一类。"""
    assert cat_of("土豆") != cat_of("菠菜")


def test_dried_veg_goes_to_dry_goods():
    assert cat_of("干香菇") == "干货调味"


def test_starch_is_staple_not_veg():
    assert cat_of("粉条") == "主食粮油"


def test_mapping_file_can_override(tmp_path: Path):
    """改口径只改文件，不动代码。"""
    f = tmp_path / "m.csv"
    f.write_text("# 注释行不该被当表头\n一级分类,品类,说明\n菌藻类,干货调味,测试覆盖\n", encoding="utf-8")
    cm = CategoryMap.load(map_path=f)
    food = table().resolve("香菇")
    assert cm.category_of(food) == "干货调味"


def test_dry_food_keeps_dried_veg(tmp_path: Path):
    """覆盖映射表时，蔬果加工品仍然要落干货调味。"""
    f = tmp_path / "m.csv"
    f.write_text("一级分类,品类\n蔬菜类及其制品,其他鲜蔬\n", encoding="utf-8")
    cm = CategoryMap.load(map_path=f)
    assert cm.category_of(table().resolve("干香菇")) == "干货调味"
