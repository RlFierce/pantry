from pathlib import Path

from pantry import conf


def test_missing_file_uses_defaults(tmp_path: Path):
    c = conf.load(tmp_path / "nope.conf")
    assert c.min_meal_photos == 3
    assert c.cycle_of("绿叶菜") == 5


def test_file_overrides():
    c = conf.load.__globals__["DEFAULT_CONF"]
    loaded = conf.load(c)
    assert loaded.cycle_of("干货调味") == 60
    assert loaded.max_list == 5


def test_partial_and_fullwidth(tmp_path: Path):
    f = tmp_path / "m.conf"
    f.write_text("min_meal_photos ＝ 5  # 全角等号\ncycle.绿叶菜 = 3\n乱写的行\n", encoding="utf-8")
    c = conf.load(f)
    assert c.min_meal_photos == 5
    assert c.cycle_of("绿叶菜") == 3
    assert c.cycle_of("水果") == 10  # 没写的保持默认


def test_broken_value_does_not_crash(tmp_path: Path):
    """这是提醒功能，不是记账：一行写错不该让整条链挂掉。"""
    f = tmp_path / "m.conf"
    f.write_text("min_meal_photos = abc\ncycle.水果 = ???\n", encoding="utf-8")
    c = conf.load(f)
    assert c.min_meal_photos == 3
    assert c.cycle_of("水果") == 10
