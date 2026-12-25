# 策略设计文档 — 因子选择与买卖信号生成

> 基于 `strategies/` 目录下各策略源码分析生成，覆盖所有已注册策略。
> 策略注册表见 `main.py` 中的 `STRATEGY_MAP` / `INDEX_STRATEGY_MAP` / `ETF_STRATEGY_MAP`。

---

## 〇、信号约定与总览

### 0.1 信号约定

所有策略 `generate_signals(df)` 返回与行情 `df.index` 对齐的 `pd.Series`，取值如下：

| 信号值 | 含义 | 报告中显示 |
|:---:|---|---|
| `1` | 买入 | 买（绿色/红色加粗，视上下文） |
| `0` | 观望 | 观 |
| `-1` | 卖出 | 卖 |

> **信号值约定**：买入 `+1`、卖出 `-1`、观望 `0`。
> 回测中（fraction 模式）仓位水平 `in_position` 为 0~1 浮点数，按 `±1` 累加/递减并封顶：`in_position<1` 时买入、`>0` 时卖出。
>
> 质价融合策略会额外在 `signals.attrs` 中附加 `combined_score`（综合得分）、`z_score`（Z 分数）与 `stock_type`（标的类型）。
>
### 0.1.1 每日信号综合打分

`analyze` / `scan` 总是对股票最新交易日信号计算 11 指标综合打分并输出。该评分不参与买卖信号生成。

每个指标独立取 `-1 / 0 / +1`：

| # | 指标 | +1 条件 | -1 条件 | 0 条件 |
|---|------|---------|---------|--------|
| 1 | DMI | `ADX14>=20` 且 (`+DI>-DI` 或 (`+DI>+DI[1]>+DI[2]` 且 `(-DI-+DI)<20`)) | `ADX14>=20` 且 (`+DI<-DI` 或 (`+DI<+DI[1]<+DI[2]` 且 `(+DI--DI)<20`)) | 其余 |
| 2 | MACD | `BAR > BAR.shift(1) > BAR.shift(2)` | `BAR < BAR.shift(1) < BAR.shift(2)` | 其余 |
| 3 | OBV | `OBV>OBV_MA5>OBV_MA10` 且 `close>price_MA5>price_MA10` | `OBV<OBV_MA5<OBV_MA10` 且 `close<price_MA5<price_MA10` | 其余 |
| 4 | BIAS20 | `-3% <= BIAS20 <= 6%` | `BIAS20>8%` | 其余 |
| 5 | RSI | `(RSI14<40 且 RSI金叉) 或 RSI14<30` | `(RSI14>60 且 RSI死叉) 或 RSI14>70` | 其余 |
| 6 | BOLL | `close.shift(1)<=LOWER`，或最近5日最大 `close<UPPER` 且 `UPPER>close>MIDDLE` | `close.shift(1)>=UPPER`，或最近5日最小 `close>LOWER` 且 `MIDDLE>close>LOWER` | 其余 |
| 7 | WR | 正向 `WR>80`（超卖） | 正向 `WR<20`（超买） | 其余 |
| 8 | ATR持仓 | 浮盈且距 ATR 止损超过 1 个 ATR | 距止损不足 0.5 个 ATR，或浮亏<=-5% | 其余或无持仓 |
| 9 | KDJ | `D<20` 且 `J<0` | `D>80` 且 `J>100` | 其余 |
| 10 | SAR | `close>SAR` 且 `MA5>MA10` | `close<SAR` 且 `MA5<MA10` | 其余 |
| 11 | CLV | `CLV>0.7` 或 `CLV_MA5>0.3` | `CLV<-0.7` 或 `CLV_MA5<-0.3` | 其余 |

补充口径：

- `OBV_MA5` / `OBV_MA10` 为 OBV 的 5 / 10 日均值；`price_MA5` / `price_MA10` 为收盘价的 5 / 10 日均值。
- DMI 评分中的 `+DI[1]` / `+DI[2]` 分别为前一/前二交易日的 `+DI`。
- MACD 柱连续 2 根放大指 `BAR > BAR.shift(1) > BAR.shift(2)`；连续 2 根缩短指 `BAR < BAR.shift(1) < BAR.shift(2)`。
- BOLL 的“最近5日”包含当前交易日；`LOWER/MIDDLE/UPPER` 为当日布林带下轨/中轨/上轨。
- RSI 金叉/死叉按 `RSI6` 上穿/下穿 `RSI12` 判断，即 `RSI6.shift(1) <= RSI12.shift(1)` 且 `RSI6 > RSI12` 为金叉，反向为死叉。
- ATR 持仓分数用当日组合买入/卖出信号模拟持仓：任一卖出优先，否则任一买入；未持仓时 ATR 分量记 0。
- 内部 `WR14` 为 `-100~0` 方向，正向 WR = `-WR14`，范围 `0~100`；缺少 `WR14` 时用 `calc_wr(df, 14)` 现算。
- KDJ 读取 `KDJ_D` / `KDJ_J`（`add_all_indicators` 已计算），`D<20 且 J<0` 记 +1，`D>80 且 J>100` 记 -1。
- SAR 读取 `SAR` / `MA5` / `MA10`（`add_all_indicators` 已计算），`close>SAR 且 MA5>MA10` 记 +1，`close<SAR 且 MA5<MA10` 记 -1。
- CLV = `(2*close - high - low) / (high - low)`；`CLV_MA5` 为 CLV 的 5 日均值；高低价相等时 CLV 为 `NaN`。
- 输出格式：

```text
+3 (++0++00-00)
```

- 最前面为 11 项合计分值；
- 括号内按 DMI、MACD、OBV、BIAS、RSI、BOLL、WR、ATR、KDJ、SAR、CLV 顺序输出，`+` 为 +1，`-` 为 -1，`0` 为 0。

实现：`core/signal_score.py:compute_signal_score()`；始终加入 analyze 最新信号表和 scan 结果表。

analyze 最新信号表后会附备注 `综合打分排位：DMI|MACD|OBV|BIAS| RSI|BOLL|WR|ATR| KDJ|SAR|CLV`，说明“综合打分”括号内各位置的指标顺序。

当没有买入/卖出信号时，analyze 会列示观望股票中综合打分最高和最低的各 3 只；scan 在 `--verbose 1` 下列示最高和最低的各 1 只。

钉钉通知（`--notify`）在标题行之后增加大盘趋势行，如 `沪深300：跌势；中证1000：涨势`（直接显示 涨势/跌势/震荡）。

### 0.1.2 信号质量表（`--verbose [N]`）

`analyze` / `backtest` 设置 `--verbose 1` 时，HTML 报告增加「信号质量表」，按策略分表展示全部非观望信号：

| 栏目 | 说明 |
|---|---|
| 日期 | 信号发生交易日 |
| 股票代码 | 标的代码 |
| 收盘价 | 信号日收盘价 |
| 信号 | `买入` 或 `卖出` |
| 5日涨幅 | `(信号后第5个交易日收盘价 / 信号日收盘价 - 1) × 100%`；未来交易日不足5日显示 `N/A` |
| 信号质量 | 好：买入信号 5日涨幅 > 2%，卖出信号 5日涨幅 < -2%；差：买入信号 5日涨幅 < -2%，卖出信号 5日涨幅 > 2%；中：-2% ~ 2%（含边界）；无法计算为 `N/A` |
| 综合评分 | backtest 专有：信号日该策略的每日综合打分值，如 `+4`、`-3`、`0`；无法计算为 `N/A` |
| 持仓天数 | backtest 专有：实际买入信号行填写 `*`；实际卖出信号行填写对应交易的实际持仓交易日数 |
| 收益率 | backtest 专有：仅在实际卖出信号行填写，对应交易从买入到卖出的收益率 |
| 信号原因 | 该买入/卖出信号的具体原因，BOMA 输出信号编号，如 `B1：买入信号BOLL/B2：买入信号MACD1` |

该表位于 HTML 报告末尾。backtest 中，若某条信号实际产生了交易，则“信号”栏显示为 `买入*` / `卖出*`；实际买入行在「持仓天数」填写 `*`，实际卖出行填写「持仓天数」「收益率」。backtest HTML 不再输出交易明细表。`--verbose 0` 时不输出信号质量表；`--notify` 不会单独触发表。

### 0.2 策略分类总览

| 分类 | 策略（显示名） | 注册 key | 适用标的 |
|------|------|---------|---------|
| 技术指标类 | BOMA 策略（BOLL/MACD/DMI/KDJ 组合信号） | `boma` | 个股 / ETF |
| 多因子类 | 质价融合策略 | `quality_value` | 个股 / ETF |
| 基准对照 | 买入并持有策略 | `hold` | 个股 / ETF |

> `-g all` 展开为 `ALL_SELECTION = ['boma','hold']`；ETF 模式的 `-g all` 另含 `quality_value`。
> 原 MA1030、MACD、MACD1、KDJ、布林带、SAR 策略已移除，不再支持对应 `-g` 参数。

### 0.3 数据来源（`--src`）

行情数据由 `DataFetcher` 获取，通过 `--src` 指定数据通道：

| `--src` | 取数方式 | 失败回退 |
|:---:|---|---|
| `auto`（默认） | 首次需要网络取数时对 sina / baostock / eastmoney 并行测速，取最先响应的源；起始日早于 `2023-01-01` 时用 baostock / eastmoney / akshare | 按固定顺序回退 |
| `sina` | 新浪 K 线 API（原始价，约 1000 条） | Baostock → 东方财富 → akshare |
| `baostock` | Baostock（`adjustflag=3`，原始价） | 新浪 → 东方财富 → akshare |
| `eastmoney` | 东方财富 K 线 API（`fqt=0`，原始价） | 新浪 → Baostock → akshare |
| `akshare` | akshare 新浪日线（`stock_zh_a_daily`，原始价，长历史） | 新浪 → Baostock → 东方财富 |

- **`auto` 测速规则**：首次需要网络取数时并行访问三个站点（sina/eastmoney 取 K 线接口、baostock 取 TCP 连接耗时），一旦有源最先成功返回即中断其余测速并选用该源；其余源只作失败回退，不再做速度排名。`akshare` 作为长历史兜底源排在最后。
- **历史区间限制**：起始日期早于 `2023-01-01` 时，sina 的约 1000 条上限无法覆盖，自动排除 sina，改用 baostock / eastmoney / akshare（后两者可覆盖长历史）。
- **所有网络源只返回原始价**：复权在读取后于内存中完成，默认前复权（qfq）。
- **结束日期为当天**：直接走网络获取全部原始 K 线，不读写数据库。
- **结束日期非当天**：先读数据库原始 K 线（`daily_kline.adjust_type='raw'`），检查起始/结束偏差与 >3 天中间间隙，仅对缺失时段走网络补齐并回写数据库，最后统一内存复权。
- `eastmoney` 不提供股票列表接口；`scan` / 随机抽样会回退到其它通道。
- **回测 HTML 报告**在概要区显示本次实际使用的数据来源（如 `sina`、`db`、`db+network`；批量回测可能显示 `sina, baostock`）。
- 适用于 `analyze` / `scan` / `backtest` / `compare` / `indicators`；`strategy_rank_test.py` 亦支持 `--src` 并透传给 `backtest`。
- 数据获取起点 = 分析/回测 `start` 前推 90 自然日（`_ANALYSIS_WARMUP_DAYS`）以正确计算指标，计算后截断回 `start`。
- **股票列表同样遵守 `--src`**：`get_stock_list()` 首选源失败时自动切换备用源；sina 走行情中心分页，
  baostock 走最近交易日全市场快照。Baostock 不提供总市值，市值排序在该源下不生效并给出警告。
- 实现见 `core/data_fetcher.py`（`set_primary_source` / `_get_a_stock_data` / `get_stock_list`），数据格式详见 `doc/data_structure.md`。

### 0.4 统一阈值配置（`squant.toml` 的 `[tool.stock-quant.thresholds]`）

阈值集中在 `squant.toml` 的 `[tool.stock-quant.thresholds]` 节，策略未显式传参时自动读取（`core/thresholds.py`），**以配置当前值为准**：

| 配置项 | 代码回退默认 | 作用 |
|------|:---:|------|
| `PE_THRESHOLD` | 100 | `scan` 选股 PE 上限：`PE > 该值` 剔除（不参与策略信号） |

- 原 BOLL/RSI 专用阈值已随对应独立策略移除。
- 构造参数显式传入时以传入值为准；ATR 动态止损可通过 `use_atr_stop=False` 禁用。
- 加载结果在进程内缓存，修改配置后需重新启动进程生效。

---

### 0.5 大盘趋势（Market Trend）

大盘趋势用于调整策略原始信号，并在 `backtest` 单持仓轮动执行中提供市场环境判断。实现位于 `core/market_trend.py`，结果按需计算并进程内缓存，不写入数据库。

#### 数据来源

| 数据 | 来源 | 说明 |
|------|------|------|
| 趋势指数 | 沪深300 `000300` / 中证1000 `000852` | 个股按总市值选择：>200亿用沪深300；<200亿或无法取得市值用中证1000；AkShare 作为长历史兜底 |
| 涨跌家数 | `market_breadth` 表 | `universe_code='ALL_A'`，读取 `advance_count` / `decline_count` |
| RSI14 | 指数日线 | 辅助展示（不参与涨势/跌势/震荡判定） |
| ADR(10) | 实时计算 | `ADR10 = 近10日上涨家数之和 / 近10日下跌家数之和`；**不是** `market_breadth.adr_ma10`（后者是日 ADR 的 10 日均值） |
| BIAS20 | 指数日线 | `BIAS20 = (close - MA20) / MA20` |

#### 个股市值对应指数

| 总市值 | 使用指数 |
|--------|----------|
| > 200 亿元 | 沪深300 `000300` |
| <= 200 亿元或无法取得市值 | 中证1000 `000852` |

个股信号过滤等行为使用该股票对应的指数趋势；ATR 止损倍数也按该趋势动态调整。

#### 状态判定

| 状态 | 条件 |
|------|------|
| `涨势` | ((`close>MA20>MA60`) OR (`ADX14>=25` AND `+DI>-DI`) OR `ADR10>1.3`) AND 前一日非跌势 |
| `跌势` | ((`close<MA20<MA60`) OR (`ADX14>=25` AND `+DI<-DI`) OR `ADR10<0.7`) AND 前一日非涨势 |
| `震荡` | 非涨势、非跌势 |

其中：

- `slope5` 仍会在趋势结果中返回，但不再参与涨势/跌势状态判定；
- `ADR10 = 最近10个有效交易日上涨家数之和 / 最近10个有效交易日下跌家数之和`；`advance_count=0 AND decline_count=0` 的日期视为无效并跳过；ADR 数据不足时按 `ADR=1` 处理；
- `ADR10>1.3` 可单独触发涨势；DMI 涨势分支不再要求 ADR。

状态赋值顺序（逐日依赖前一日状态）：

```text
默认首日前一日状态为震荡
→ 跌势原始条件成立 且 前一日非涨势：跌势
→ 否则涨势原始条件成立 且 前一日非跌势：涨势
→ 其余：震荡
```

> 已取消“过渡”“未知”“超涨”“超跌”状态；不满足涨势/跌势时统一记为“震荡”。
> 若涨势与跌势原始条件同时成立，按当前赋值顺序由“跌势”优先。

#### 应用位置

| 位置 | 行为 |
|------|------|
| `analyze` / `scan` 控制台与 HTML | 同时显示沪深300与中证1000的趋势状态、日期及具体触发原因 |
| `backtest` 单持仓卖出 | `--maxdrawdown [ratio]` 控制 ATR 动态止损 |
| `--maxdrawdown [ratio]`（所有命令） | ATR 动态止损倍数；默认 ratio=2.5，始终启用 |
| ATR 倍数调整 | 个股涨势：N×1.1；个股跌势：N×0.9；其余：N |
| 期末处理 | 期末仍按最后一个交易日收盘强制平仓 |

说明：

- 已移除 analyze/scan/backtest 中按大盘趋势在买入侧统一禁买的过滤；
- 大盘趋势仍用于展示、BOMA 相关条件、ATR 倍数调整等；
- `market_trend_states()` 供回测按日取状态，`analyze_market_trend()` 供界面显示最新状态；
- 两个函数均使用 `lru_cache`，数据库刷新后需重启进程或清理缓存才能立即生效。

#### 代码位置

| 功能 | 位置 |
|------|------|
| 配置读取 | `core/market_trend.py:get_market_trend_index()` |
| ADR(10) 计算 | `core/market_trend.py:_fetch_adr_series()` |
| 逐日状态判定 | `core/market_trend.py:classify_market_trend_series()` |
| 区间状态序列 | `core/market_trend.py:market_trend_states()` |
| 最新趋势分析 | `core/market_trend.py:analyze_market_trend()` |
| 涨跌家数读取 | `core/db.py:fetch_market_breadth_counts()` |
| 屏幕/HTML 显示 | `main.py:_format_market_trend()` / `_print_market_trend()` / `_market_trend_html()` |
| 大盘趋势相关策略条件 | BOMA 全局买入黑名单及其它策略内部条件；不再统一按跌势禁买 |
| `--maxdrawdown` | `main.py:_set_maxdrawdown()` / `_build_strategy_instance()` |
| onestock 买卖行为 | `main.py:_run_onestock_backtest()` |
| 趋势指数配置 | `squant.toml` → `market_trend_index` |

#### 个股趋势（analyze）

- 函数：`core.market_trend.analyze_stock_trend(df, end_date=None)`、`classify_stock_trend_series(df)`。
- 数据源：传入的个股日线 DataFrame（需含 MA20/MA60、ADX14、RSI14 等；缺失时自动补算指标）。
- 规则：与大盘趋势相同，但**不使用 ADR**；因此：
  - `涨势`：`((close>MA20>MA60) OR (ADX14>=25 AND +DI>-DI)) AND 前一日非跌势`；
  - `跌势`：`((close<MA20<MA60) OR (ADX14>=25 AND +DI<-DI)) AND 前一日非涨势`；
  - 其余为 `震荡`。
- 展示：HTML 汇总报告的“最新信号表”增加 `个股趋势` 栏；单只股票 HTML 报告头部也会显示。

---

### 0.6 买卖相关命令行选项

以下选项直接影响买入/卖出信号的生成、过滤、持仓与风控；未列出的数据源/日期/输出选项见对应命令帮助。

| 选项 | 适用命令 | 作用 | 默认/说明 |
|------|----------|------|-----------|
| `-g, --strategy` | analyze / scan / backtest | 选择策略（逗号分隔，`all` 展开为内置选择集） | 默认 `boma` |
| `--maxdrawdown [ratio]` | analyze / scan / backtest / compare | ATR 动态止损：`stop=max(前一日stop, close-ratio*ATR14)` | 默认 `2.5`，始终启用；倍数按个股趋势调整：涨势 ×1.1、跌势 ×0.9、震荡 ×1.0 |
| `--limit [MASK]` | analyze / scan / backtest | 限制买入四位掩码，顺序：ST、PE、价格、总市值；1 启用、0 关闭；仅输入 `--limit` 等价于 `--limit 1111` | 默认关闭；阈值见 `[tool.stock-quant.limit]` |
| `-b, --buy-date` | analyze | 指定日期若未持仓，则强制产生买入信号并进入持仓 | 格式 `YYYYMMDD`；默认不强制 |
| `--switch s1s2s3s4s5s6` | analyze / scan / backtest / compare | 条件组开关：买白/买黑/卖白/卖黑/全局买黑/全局卖黑；1启用，0停用 | 默认 `111111` |
| `--verbose [N]` | analyze / scan / backtest | N=0 关闭详细输出，N=1 开启；analyze/backtest 的 HTML 增加信号质量表 | 默认 `1` |
| `--swbuy MASK` | analyze / scan / backtest / compare | BOMA 买入信号位置开关，顺序：BOLL、MACD1、MACD2、ADX、TREND、KDJ、SAR；1启用、0失能 | 默认读取 `[tool.stock-quant.boma]`；优先于配置；超出信号数的位忽略 |
| `--swsell MASK` | analyze / scan / backtest / compare | BOMA 卖出信号位置开关，顺序：BOLL1、BOLL2、MACD1、MACD2、TREND、ATR、KDJ、SAR；1启用、0失能 | 默认读取 `[tool.stock-quant.boma]`；优先于配置；超出信号数的位忽略 |
| `-n, --num-positions` | backtest | 同时持有的最大股票数 N | 默认 `1` |
| `--fixcapital` | backtest | 每笔买入金额固定为 `初始资金/N`；现金不足仍买入，现金可为负 | 默认关闭 |
| `-c, --capital` | analyze / scan / backtest / compare | 初始资金（万元） | 默认 `100` |
| `-i, --index` | analyze | 指数分析模式（使用通用策略） | 默认关闭 |

**配置开关**

- `[tool.stock-quant.boma]`：为 BOMA 的每个买卖信号单独设置开关（`1` 启用、`0` 忽略）；未配置默认启用。
- `--swbuy` / `--swsell`：按位置覆盖上面的配置；未覆盖的位置继续读取 `[tool.stock-quant.boma]`，未提供掩码时完全按配置执行。
- `[tool.stock-quant.limit]`：`LIMIT_PRICE`、`LIMIT_PE`、`LIMIT_CAPITAL`（亿元）；ST 是否启用由掩码第 1 位控制。
- `[tool.stock-quant.thresholds]`：RSI/PE/ADX 等策略阈值。

**组合关系**

- 买入侧：`-g` 选策略 → BOMA 配置开关筛选信号 → BOMA 全局买入黑名单 → `--limit` 个股禁买 → `-b` 强制买点 → 资金/持仓规则（`-n`、`--fixcapital`、`-c`）。
- 卖出侧：策略自身卖出信号 + `--maxdrawdown` 的 ATR 动态止损。

**backtest 选股顺序**

- 先按 `-g` 的策略顺序；
- 同一策略内，先优先选择个股趋势为 `涨势` 的股票；
- 个股趋势相同（同为涨势或同为非涨势）时，再按“综合打分”从高到低排序；
- 综合打分相同则按股票池顺序（`-sf` 文件顺序 / `-s` 顺序 / `--random` 随机顺序）；
- 当日卖出后空出的仓位可立即再次买入符合条件的股票。

**backtest 报告文件名**

```
back_<股票池>_<开始yymmdd>_<结束yymmdd>_<选项信息>_<收益率>_<创建时间mmddHHMM>.html
```

- 股票池：`-sf` 文件名（不含扩展名）；`-s` 时为股票代码，多个代码用 `_` 连接；默认股票池为 `pool`。
- 选项信息：`md<maxdrawdown>`、`l<limit>`、`sw<switch>`、`b<swbuy>`、`s<swsell>`、`n<num-positions>`；`l/b/s` 未指定时省略。
- 收益率：总收益率百分数的整数部分，`p` 表示 profit percent；亏损保留负号，如 `p-25`。
- 创建时间：文件生成时的月日时分，如 `12121610`。
- 示例：`back_pool_230101_251230_md3_l1_sw110011_b11110000_s10100000_n2_p25_12121610.html`。

---

## 一、技术指标类策略

### 1.1 BOMA 策略 (BOMAStrategy)

**定位：** BOLL、MACD、KDJ等 与 DMI 条件组合策略。

**信号编号：** `B1` 买入信号BOLL、`B2` 买入信号MACD1、`B3` 买入信号MACD2、`B4` 买入信号ADX、`B5` 买入信号TREND、`B6` 买入信号KDJ、`B7` 买入信号SAR；`S1` 卖出信号BOLL1、`S2` 卖出信号BOLL2、`S3` 卖出信号MACD1、`S4` 卖出信号MACD2、`S5` 卖出信号TREND、`S6` 卖出信号ATR、`S7` 卖出信号KDJ、`S8` 卖出信号SAR。屏幕与报告的信号原因会显示为 `B1：买入信号BOLL` / `S1：卖出信号BOLL1` 形式。

| 编号 | 信号 | 条件 |
|:---:|---:|---|
| B1 | 买入信号BOLL | `BOLL下轨反弹`；白名单（需满足≥2/4）：`MACD_BAR>MACD_BAR[1]`、`close>MA5`、`ADX14>20 AND +DI>-DI`、`DIF>0`；黑名单：`ADX14>30` AND `MA20<MA20[1]` AND `(MA20[1]-MA20)>(MA20[2]-MA20[1])` |
| B2 | 买入信号MACD1 | `MACD金叉` AND `DIF>=0`；白名单：`ADX14>20` AND `+DI>-DI`；黑名单：`ADX14<20`、`close<MA20` |
| B3 | 买入信号MACD2 | `MACD[1]金叉` AND `DIF[1]<0`；白名单（需满足≥2/3）：`BAR>BAR[1]>BAR[2]`、`成交量>5日均量`、`ADX14>20 AND -DI下行 AND +DI上行`；黑名单：`close<MA20`、`ADX14<20` |
| B4 | 买入信号ADX | `ADX14>25` AND `+DI上穿-DI` AND `ADXR>ADX` AND `close>MA5` |
| B5 | 买入信号TREND | `个股趋势进入涨势` AND (`大盘趋势=涨势` AND `ADXR<=ADX` AND `close<BOLL上轨` AND `RSI14<80`)；黑名单1：`ADX14<20` |
| B6 | 买入信号KDJ | `KDJ金叉`；白名单（需满足≥1项）：`K<20 AND 最低价创20个交易日新低 AND K不创新低` / `近3日K最大值>60 AND 40<K<60 AND (ADX>20 AND +DI>=-DI AND +DI>+DI[1])` |
| B7 | 买入信号SAR | `close[2]<SAR[2]` AND `close[1]>=SAR[1]` AND `close>=SAR`；白名单：`ADX14[1]>20 AND +DI[1]<-DI[1] AND close[1]<MA60[1]` |
| — | 买入 `1` | 买入信号BOLL OR 买入信号MACD1 OR 买入信号MACD2 OR 买入信号ADX OR 买入信号TREND OR 买入信号KDJ OR 买入信号SAR |
| S1 | 卖出信号BOLL1 | `跌破布林中轨`；白名单：`中轨走平或转下 AND 成交量≥1.2×VOL_MA5` |
| S2 | 卖出信号BOLL2 | `个股非涨势` AND `BOLL上轨回落` AND `DIF斜率<0`；黑名单：`MACD红柱增加` |
| S3 | 卖出信号MACD1 | `MACD死叉 AND -0.5*ATR14<DIF<0`；白名单（需满足≥2项）：`close<MA60 AND MA60近5日斜率向下` / `ADX>25 AND +DI<-DI` / `前10个交易日股价出现反弹，反弹高点未能突破MA60` / `死叉当天收盘价位于当日振幅下沿`；黑名单（任一）：`股价创近5日新低但DIF未创新低（底背离）` / `RSI<30 AND KDJ_J<0` |
| S4 | 卖出信号MACD2 | `MACD死叉 AND DIF>0`；白名单（需满足≥2项）：`近3日价格创20日新高，且该日DIF或MACD柱未创20日新高` / `本轮红柱峰值<上一轮红柱峰值 AND 价格本轮高点>上一轮高点` / `前3天MACD柱递减`；黑名单：`ADX>25 AND +DI>-DI` |
| S5 | 卖出信号TREND | `个股趋势进入跌势` AND `大盘趋势=跌势`；黑名单：`close<BOLL下轨`、`RSI14<20` |
| S6 | 卖出信号ATR | (`close < 移动止损价` OR `最大回撤>20%`) AND `close > BOLL下轨` |
| S7 | 卖出信号KDJ | `KDJ死叉`；白名单：`K>80 AND 最高价创20个交易日新高 AND K不创新高` |
| S8 | 卖出信号SAR | (`close[1]>SAR[1]` AND `close<SAR*0.95`) OR (`close[2]>SAR[2]` AND `SAR[1]*0.95<=close[1]<SAR[1]` AND `close<SAR`)；白名单：`ADX>20 AND +DI[1]>-DI[1] AND close<MA20` |
| — | 卖出 `-1` | 卖出信号BOLL1 OR 卖出信号BOLL2 OR 卖出信号MACD1 OR 卖出信号MACD2 OR 卖出信号ATR OR 卖出信号TREND OR 卖出信号KDJ OR 卖出信号SAR |
| — | 观望 `0` | 其余 |


**信号与持仓**

BOMA 的买入/卖出条件按交易日独立计算，不依赖当前是否持仓；因此空仓时也可能出现卖出信号，持仓时也可能出现买入信号。实际回测/交易执行时再由持仓状态决定：

- 空仓：只执行买入，忽略卖出；
- 持仓：只执行卖出，忽略买入；
- ATR 移动止损/最大回撤退出属于持仓期风险规则，只在持仓时生效。

**全局买入黑名单（BOMA）**

任一条件满足时，禁止所有 BOMA 买入信号：

| 编号 | 条件 |
|:---:|---|
| 1 | `KDJ_D>85` AND `KDJ_J>100` |
| 2 | `RSI14>85` |
| 3 | `close>BOLL_UPPER*1.05` |
| 4 | `沪深300趋势=跌势` AND `中证1000趋势=跌势` AND `个股趋势=跌势` |

后续可继续向全局买入黑名单追加条件。

**全局卖出黑名单（BOMA）**

任一条件满足时，禁止所有 BOMA 卖出信号（包括 ATR 风险退出）：

| 编号 | 条件 |
|:---:|---|
| 1 | `综合评分>5` |
| 2 | `沪深300趋势=涨势` AND `中证1000趋势=涨势` AND `个股趋势=涨势` |

**信号条件结构**

每个买入/卖出信号按三部分评估：

- **基础条件**：必须全部满足；当前表中列出的条件均属于基础条件；
- **白名单**：增强确认条件，需满足至少一半（向上取整）的条件；为空表示不额外限制；
- **黑名单**：排除条件，任意一个满足即阻止该信号；为空表示不排除。

当前买入信号BOLL 已配置 4 项白名单（需满足≥2项）和黑名单；买入信号MACD1 已配置 1 项白名单和 2 项黑名单；买入信号MACD2 已配置 3 项白名单和黑名单；买入信号TREND 已配置黑名单 `ADX14<20`；卖出信号BOLL1 基础条件 `跌破布林中轨`，白名单 `中轨走平或转下 AND 成交量≥1.2×VOL_MA5`；卖出信号BOLL2 已配置黑名单 `MACD红柱增加`；卖出信号MACD1 基础条件 `MACD死叉 AND -0.5*ATR14<DIF<0`，白名单（需满足≥2项）：`close<MA60 AND MA60近5日斜率向下` / `ADX>25 AND +DI<-DI` / `前10个交易日股价出现反弹，反弹高点未能突破MA60` / `死叉当天收盘价位于当日振幅下沿`，黑名单（任一）`股价创近5日新低但DIF未创新低（底背离）` / `RSI<30 AND KDJ_J<0`；卖出信号MACD2 基础条件 `MACD死叉 AND DIF>0`，白名单（需满足≥2项）：`近3日价格创20日新高，且该日DIF或MACD柱未创20日新高` / `本轮红柱峰值<上一轮红柱峰值 AND 价格本轮高点>上一轮高点` / `前3天MACD柱递减`，黑名单 `ADX>25 AND +DI>-DI`；买入信号KDJ 基础条件 `KDJ金叉`，已配置 2 项白名单（需满足≥1项）：`K<20 AND 最低价创20个交易日新低 AND K不创新低` / `近3日K最大值>60 AND 40<K<60 AND (ADX>20 AND +DI>=-DI AND +DI>+DI[1])`；卖出信号KDJ 已配置白名单 `K>80 AND 最高价创20个交易日新高 AND K不创新高`；卖出信号SAR 基础条件 `(close[1]>SAR[1] AND close<SAR*0.95) OR (close[2]>SAR[2] AND SAR[1]*0.95<=close[1]<SAR[1] AND close<SAR)`，白名单 `ADX>20 AND +DI[1]>-DI[1] AND close<MA20`；其余信号的白名单和黑名单均为空。

BOMA 不再使用趋势覆盖规则；大盘跌势由全局买入黑名单阻止，个股趋势不再单独屏蔽买入或卖出。

指标定义：

- `大盘涨势`：取自 `df.attrs['market_states']`（个股对应指数的每日趋势状态）；
- `个股趋势`：取自 `classify_stock_trend_series(df)`（同大盘规则但不含 ADR）；包含 涨势/跌势/震荡；
- `进入涨势`：当前状态为 `涨势` 且前一交易日状态不是 `涨势`；
- `进入跌势`：当前状态为 `跌势` 且前一交易日状态不是 `跌势`；
- `KDJ金叉`：`K` 上穿 `D`；`KDJ死叉`：`K` 下穿 `D`；
- `MACD柱加大`：`MACD_BAR > MACD_BAR[1]`；`MACD柱减小`：`MACD_BAR < MACD_BAR[1]`；
- `close贴近BOLL下轨`：`close < BOLL_LOWER + (BOLL_MIDDLE-BOLL_LOWER)/2`；`close贴近BOLL上轨`：`close > BOLL_UPPER - (BOLL_UPPER-BOLL_MIDDLE)/2`；
- `最大回撤`：持仓期间 `(最高收盘价 - close) / 最高收盘价`；ATR 卖出要求 `最大回撤>20%`；
- `BIAS20`：`(close - MA20) / MA20`；MACD2 要求 `-10%<BIAS20<0`；
- `5日均量`：`volume.rolling(5).mean()`；`当日成交量>5日均量` 即 `volume > volume.rolling(5).mean()`；
- `BOLL下轨反弹`：`close.shift(1) <= lower.shift(1)` 且 `close > lower`；
- `BOLL上轨回落`：`close.shift(1) >= upper.shift(1)` 且 `close < upper`；
- `跌破布林中轨`：`close.shift(1) >= middle.shift(1)` 且 `close < middle`；
- `ADX回落`：`ADX14 < ADX14.shift(1)`；
- `DIF斜率<0`：`DIF < DIF.shift(1)`；
- `个股非涨势`：`个股趋势 ∈ {震荡, 跌势}`；
- `MACD红柱`：`MACD_BAR > 0`；`MACD红柱增加`：`MACD_BAR > 0` AND `MACD_BAR > MACD_BAR[1]`；
- `绿柱缩短1根`：当前和上一根均为绿柱，且 `MACD_BAR > MACD_BAR.shift(1)`；
- `RSI6>RSI12`：短期 RSI 高于中期 RSI；
- `close>MA5`：收盘价站上 MA5；
- `+DI向下`：`+DI < +DI.shift(1)`；
- `-DI向上`：`-DI > -DI.shift(1)`；
- `+DI上穿-DI`：`+DI.shift(1) <= -DI.shift(1)` 且 `+DI > -DI`；
- `ADXR`：`(ADX14 + ADX14.shift(14)) / 2`。
- `移动止损价`：`stop=max(前一日stop, close-N*ATR14)`，`close < stop` 且 `close > BOLL下轨` 时卖出；N 由 `--maxdrawdown` 提供。

**参数：** `boll_period=20`、`boll_std=2`、`macd_fast=12`、`macd_slow=26`、`macd_signal=9`。

**配置开关：** `squant.toml` 的 `[tool.stock-quant.boma]` 可为每个信号单独设置开关（键需加引号），`1`=启用、`0`=关闭，缺省启用。命令行 `--swbuy` / `--swsell` 按位置覆盖对应配置，优先级更高。买入位置顺序为 BOLL、MACD1、MACD2、ADX、TREND、KDJ、SAR；卖出位置顺序为 BOLL1、BOLL2、MACD1、MACD2、TREND、ATR、KDJ、SAR。
```toml
[tool.stock-quant.boma]
"买入信号BOLL" = 1
"买入信号MACD1" = 1
"买入信号MACD2" = 1
"买入信号ADX" = 1
"买入信号TREND" = 1
"买入信号KDJ" = 1
"卖出信号BOLL1" = 1
"卖出信号BOLL2" = 1
"卖出信号MACD1" = 1
"卖出信号MACD2" = 1
"卖出信号ATR" = 1
"卖出信号TREND" = 1
"卖出信号KDJ" = 1
```
各信号仅由对应配置开关控制：`1` 启用、`0` 忽略；未配置默认启用。

> 说明：当前不再使用 RSI 过滤；卖出信号ATR 使用 ATR 移动止损或持仓最大回撤超过 20%。买入仍统一应用全局涨幅/指数/序号过滤。
> 回测 HTML 的退出原因显示为“卖出信号BOLL1/BOLL2/MACD1/MACD2/TREND/ATR”，多个条件同时满足时用“/”连接。

## 二、多因子类策略

### 2.1 质价融合策略 (QualityValueFactorStrategy)

**定位：** 融合估值、质量、筹码、增减持、波动率五个维度，加权生成综合投资价值评分并转换为买卖信号。是唯一依赖基本面/另类数据的多因子策略。

**因子选择（五个维度）**

| 维度 | 权重 | 因子 | 子权重 | 方向 |
|------|:---:|------|:---:|------|
| 估值（价值） | 0.35 | 见下方分型 | 见下方 | 见下方 |
| 质量 | 0.30 | ROE / 现金流质量 / 净利率 / 资产负债率 / 利润增长 | 0.30/0.25/0.20/0.15/0.10 | +/+/+/-/+ |
| 筹码（股东人数） | 0.15 | 股东人数变化 / 人均持股变化 | 0.6/0.4 | 减少好 / 增加好 |
| 增减持 | 0.10 | 近 12 个月累计净增持量 | 1.0 | 增持好 |
| 波动率（低波异象） | 0.10 | HV20 / MaxDD(250) / ATR14/close | 0.40/0.35/0.25 | 越低越好 |

**估值因子分型**

| 标的类型 | 判别 | 因子 | 子权重 |
|------|------|------|:---:|
| broad_index | 宽基指数代码 / ETF | pe_ttm, pb | [0.55, 0.45] |
| growth | 300/301/688 开头 | ps, pcf | [0.55, 0.45] |
| dividend | 默认 | pe_ttm, pb, ps | [0.40, 0.35, 0.25] |

**打分方式：** 各维度分别做分位数打分（估值逐日 / 质量按公告日 + ffill / 筹码按报告期 + ffill / 增减持按公告日 + ffill / 波动率逐日），得分均归一化到 0~1；再按有效维度权重动态归一化加权求和。

**滚动 Z-score 标准化：** 综合得分 combined 集中在小区间（如 0.4~0.7），直接阈值判断容易误判。因此先对 combined 轻度平滑（`rolling(3).mean()`），再做滚动 Z-score 标准化（窗口 20），用 Z 值阈值判定信号：

```
combined_smooth = combined.rolling(3).mean()
z_t = (combined_smooth,t - μ_window) / σ_window
```

**买卖信号生成（基于 Z 值）**

| 信号 | 条件 | 说明 |
|:---:|---|---|
| 买 `1` | `z >= z_buy (1.0)` | 综合评估显著优于常态 |
| 卖 `-1` | `z <= z_sell (-1.0)` | 综合评估显著劣于常态 |
| 观望 `0` | `-1.0 < z < 1.0` | 中性 |

**参数**

| 参数 | 默认 | 说明 |
|------|:---:|------|
| `score_smooth_window` | 3 | 综合得分轻度平滑窗口 |
| `score_z_window` | 20 | 滚动 Z-score 窗口 |
| `z_buy` | 1.0 | 基础买入 Z 阈值 |
| `z_sell` | -1.0 | 基础卖出 Z 阈值 |
| `value_weight` | 0.35 | 估值维度权重 |
| `quality_weight` | 0.30 | 质量维度权重 |
| `shareholder_weight` | 0.15 | 筹码维度权重 |
| `insider_weight` | 0.10 | 增减持维度权重 |
| `volatility_weight` | 0.10 | 波动率维度权重 |

**设计要点：** 单维度数据缺失时按剩余有效维度权重比例重新归一化，宽基指数自动跳过筹码/增减持维度；全部维度缺失时返回全 0 信号。`combined_score`、`z_score`、`z_buy`/`z_sell` 写入 `signals.attrs` 供图表展示（质价子图显示「综合得分Z」曲线与 ±阈值参考线）。

---

## 三、组合类策略

### 3.1 买入并持有策略 (HoldStrategy)

**定位：** 基准对照策略，用于衡量其它策略相对"买入持有"的超额收益。

- 信号：从分析期 start 起全部买入（`1`）并持有到分析期结束（`warmup=0`），无任何卖出信号
- 回测结果（fraction 模式）：1 次买入、0 次卖出，权益曲线即纯买入持有表现
- 参数：`warmup=0`（预热天数，信号从 start 起即可考虑）

---

## 四、信号生成方式汇总对比

| 策略 | 信号类型 | 因子类别 | 频度 | 反转/趋势 |
|------|:---:|------|------|------|
| BOMA | 条件组合 | BOLL/MACD/DMI/KDJ + 趋势/评分过滤 | 日频 | 趋势 + 均值回归 |
| 质价融合 | Z 值阈值（平滑+滚动标准化） | 五维基本面/另类 | 估值/波动日频，其余低频 ffill | 价值回归 |
| 买入并持有 | 固定信号 | 无（基准对照） | 一次性买入后持有 | 趋势跟踪 |

**共通约定：**

1. 所有技术指标类策略用 `shift(1)` 检测"交叉/穿越边沿"，仅在触发当日出信号，其余为观望。
2. 所有策略信号序列索引与行情 `df.index` 严格对齐，值为 `1/-1/0`。
3. 除质价融合外，其余策略仅依赖 `close`（及可选 `volume`），无外部数据依赖；RSI 过滤优先取 `RSI14`，缺失时按 `close` 用 `calc_rsi` 现算。
4. BOMA 在策略内部应用自身白名单、黑名单及全局买卖黑名单。

---

## 五、遗留策略说明

以下为历史或已移除策略说明：

| 文件 / 策略 | 说明 |
|------|------|
| `strategies/value_factor.py` | 早期估值因子策略（PE/PB/PS/PCF），功能并入质价融合策略的估值维度 |
| `strategies/quality_factor.py` | 早期质量因子策略（ROE/现金流/净利率等），功能并入质价融合策略的质量维度 |
| `strategies/enhanced_macd.py` | 已移除（不再注册） |
| `strategies/enhanced_rsi.py` | 已移除（不再注册） |
| `strategies/ma_cross.py` / `macd_strategy.py` / `macd1_strategy.py` / `kdj_strategy.py` / `bollinger_strategy.py` | 对应 MA1030 / MACD / MACD1 / KDJ / 布林带策略已删除 |