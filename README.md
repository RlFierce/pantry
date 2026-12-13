# 物资管理（pantry）

从餐照与小票推断**「什么压着没吃」**，出按品类的补货清单。

业务系统层的独立系统，与**卡路里登记**并列：只共用食物主数据（成分表），不互相调用。

## 它不做的事

- **不存库存数量**。餐照分不清 2 个还是 3 个西红柿，任何"还剩 X 个"都是编的。
- **不自动扣减**。出现一次不代表吃了一整份。
- **不主动推送**（一期）。只出页面清单，人主动来看。
- **落不到成分表的食材不记**。血肠、玉米饼、宫保鸡丁宁可不记，也不硬塞品类。

## 两个时钟

| 钟 | 量什么 | 回答 |
|---|---|---|
| 日历钟 | 距上次出现在餐照里的天数 | 该不该吃了 |
| 证据钟 | 这段时间拍了几个餐次的餐照 | 有没有资格说你没吃 |

只按日历天算，出差一周回来冰箱里每样东西都会喊"该吃了"，清单立刻变噪音。
所以两个都满足才提醒；不够就只标"存疑"，不计入清单。

另外一条：**东西买了没吃，和压根没买，从餐照上看一模一样**。小票（`kind=material_in`）
补上第二个时间轴，于是可以说「菠菜 8 天前买的还没动，先吃它」——这句不靠任何推断。

## 结构

```
pantry/
├── foods.py        成分表读取 + 名字解析（落不到就返回 None，不猜）
├── categories.py   食材 → 9 个补货品类（绿叶菜自带一类，不能被土豆救掉）
├── conf.py         参数（material.conf，缺文件用默认值，不报错）
├── db.py           两张表：food_events、category_snooze
├── ingest.py       契约条目 → 事实（meal → seen，material_in → bought）
├── heat.py         三步判定 + 清单文案
└── cli.py          list / meal / buy / conf
```

**派生值一个都不落库**（超期天数、品类 last_seen、清单）。参数以后一定会调，
落库等于把旧判断冻住。

## 口径都在文件里，不在代码里

| 文件 | 管什么 |
|---|---|
| `data/category_map.csv` | 一级分类 → 补货品类。改口径只改这张表 |
| `data/leafy.txt` | 哪些算绿叶菜 |
| `data/alias.txt` | 口语名 → 成分表名（大米→稻米、面粉→小麦粉） |
| `data/material.conf` | 补货周期、证据钟门槛、清单条数、收起天数 |

`data/source.txt` 记录成分表的 sha256，`tests/test_foods.py` 会校验——
表被换掉必须显式确认，整张清单的口径都建在它上面。

## 跑

```bash
python3 -m venv .venv && .venv/bin/pip install pytest
.venv/bin/python -m pytest                    # 38 例
.venv/bin/python scripts/replay.py            # 用四张餐照数据回放三个场景
.venv/bin/python -m pantry.cli list
.venv/bin/python -m pantry.cli meal --entries '[{"name":"菠菜"}]' --date 2026-12-13
.venv/bin/python -m pantry.cli buy  --items  '[{"name":"菠菜","qty":0.5,"unit":"kg"}]'
```

## 一处刻意的扩展

`food_events.food_id` 除成分表编号外，还允许合成 ID `#cat:<品类>`：
人点「买了绿叶菜」时，他并不知道买的是菠菜还是油菜，记到某个具体食材上，
那个食材的 `last_bought` 就是编的。所以品类级入库单独记一行，前缀 `#` 表明它
不是成分表条目。查询时它只参与品类计时，不进食材明细。

## 已知边界

- 冷冻类在成分表里没有对应维度，现在靠 `category_map.csv` 映射不出来——
  需要入库时带"冷冻"标记，一期没做。
- 复合菜（宫保鸡丁）不记，只记能落到成分表的原料。
- 同一餐同一食材只记一次，重复导入同一张照片是幂等的。
