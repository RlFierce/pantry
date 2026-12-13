import hashlib
import re
from pathlib import Path

from pantry.foods import DEFAULT_CSV, is_processed, split_name, table


def test_csv_is_the_recorded_one():
    """成分表被换掉必须显式确认：整张清单的口径都建在它上面。"""
    src = (Path(__file__).resolve().parent.parent / "data" / "source.txt").read_text(encoding="utf-8")
    want = re.search(r"sha256：(\w+)", src).group(1)
    got = hashlib.sha256(DEFAULT_CSV.read_bytes()).hexdigest()
    assert got == want, "成分表换了，先更新 data/source.txt 并同步 calorie-tracker"


def test_split_name_takes_aliases_out():
    core, aliases = split_name("马铃薯［土豆、洋芋］")
    assert core == "马铃薯"
    assert aliases == ("土豆", "洋芋")


def test_processed_words():
    assert is_processed("白菜（脱水）")
    assert is_processed("干香菇")
    assert not is_processed("大白菜（代表值）")


def test_daily_words_resolve():
    t = table()
    assert t.resolve("土豆").code == t.resolve("马铃薯").code
    assert t.resolve("青菜").name.startswith("小白菜")
    assert t.resolve("大米").name.startswith("稻米")
    assert t.resolve("面粉").name.startswith("小麦粉")


def test_fresh_wins_over_dried():
    """说「白菜」不能落到「白菜（脱水）」——那是干货，不是一把青菜。"""
    t = table()
    food = t.resolve("白菜")
    assert food is not None and not food.processed
    assert food.name.startswith("大白菜")


def test_explicit_dried_is_respected():
    t = table()
    food = t.resolve("干香菇")
    assert food is not None and food.processed


def test_unknown_returns_none_not_a_guess():
    """落不到成分表就不记。硬凑一个品类，整张清单就没人信了。"""
    t = table()
    for name in ("血肠", "玉米饼", "宫保鸡丁", "外卖"):
        assert t.resolve(name) is None, name
