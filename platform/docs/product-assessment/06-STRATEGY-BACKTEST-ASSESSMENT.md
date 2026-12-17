# 06 — 策略中心与回测中心深度评估

> **分析阶段**：阶段 4（只读源码深度审计）
> **核心审计对象**：`strategies.py`、`strategy_versions.py`、`backtests.py`、`pit_backtest.py`、`versioned_runs.py`、`backtest_metrics.py`、`backtest_comparisons.py`、`engines/qlib_local.py`、`engines/predict_backtest_local.py`

---

## 一、核心定性结论

- **策略中心（成熟度 L2—L3）**：策略定义**能被真实执行**（非空 JSON 壳），且具备不可变版本管理与来源追溯（`strategy_versions.py`）；但策略表达能力极窄，仅内置 **3 种极简固定模板**，不支持组合规则、自定义因子/脚本、止损止盈、仓位/风控参数或 AI 辅助策略生成。
- **回测中心（合成轨道 L3—L4 / 真实 A 股 PIT 轨道 L2）**：存在 **3 套撮合执行路径**（内置规则撮合 `backtests._run_backtest`、Qlib 撮合 `qlib_local`/`predict_backtest_local`、PIT 估值撮合 `pit_backtest.run_valuation`），彼此指标口径、约束规则与版本对比能力不统一；且**真实 A 股 PIT 回测引擎存在多项会导致崩盘或净值严重失真的金融计算缺陷**（见下节与 `10-FINANCIAL-CORRECTNESS.md`）。

---

## 二、策略中心能力核查

| 能力项 | 成熟度 | 源码实现现状 | 缺口 |
| --- | --- | --- | --- |
| **规则策略 / 因子策略 / ML 策略模板** | L2—L3 | `strategies.py:33` 仅支持 3 个枚举：`close_momentum(window: 1..30)`、`prediction_topk_dropout(topk: 1..20, n_drop: 0..topk)`、`valuation_value(field ∈ {pe_ttm,pb_mrq,ps_ttm,pcf_ncf_ttm}, top_n: 1..20, hold_days: 1..20)` | 无均线/MACD/RSI/布林带等技术指标策略、无多因子打分策略、无条件组合（AND/OR）策略、无行业轮动/择时策略 |
| **AI 辅助策略生成 / 自定义策略** | **L0** | 无自然语言生成策略、无策略 DSL/表达式解析器、无安全沙箱脚本执行 | 闭环 B（AI 辅助策略研发）完全空白 |
| **买卖/调仓/仓位/风控规则** | **L1** | 全部写死在撮合器代码内：`close_momentum` 写死买 95% 现金持仓 1 天；`valuation_value` 写死每 `hold_days` 全部清仓再等权买 95% 现金 | 不支持自定义止损/止盈、单股仓位上限、行业集中度限制、最大回撤风控、动态调仓阈值（减少不必要换手） |
| **策略不可变版本管理** | L3—L4 | `strategy_versions.py` 实现版本序列（`ordinal`）、父版本追踪、SHA-256 防篡改、幂等键与兼容旧策略 ID | **重大割裂**：`pit` 引擎禁止走 `versioned_runs` 版本化回测路径（`app.py` / `backtests.py:16-28`），真实 A 股估值策略无法享受版本化复现与多回测对比 |
| **参数优化 / 策略发布 / 运行暂停 / 联动模拟交易** | **L0** | 无网格/随机/贝叶斯参数优化、无策略发布态与实盘/模拟自动运行调度器 | 策略与模拟交易完全割裂 |

---

## 三、回测中心能力与三套执行引擎对比

| 维度 | 引擎 1：内置规则基线 (`backtests._run_backtest`) | 引擎 2：Qlib 撮合 (`qlib_local` / `predict_backtest_local`) | 引擎 3：真实 A 股 PIT (`pit_backtest.py`) |
| --- | --- | --- | --- |
| **支持数据** | 合成 4 股或单个 fixture 快照 | 仅合成宇宙（`SYNTH_*`） | 真实 A 股 `pit_datasets`（腾讯 raw 日线 + Baostock 估值 + 智兔财报） |
| **支持策略** | `close_momentum` | `close_momentum`、`prediction_topk_dropout` | `close_momentum`（调引擎 1）、`valuation_value`（`run_valuation`） |
| **初始资金 / 基准** | 写死 `100,000` CNY；无基准 | 写死 `100,000` CNY；基准写死 `synthetic_zero_return_series` | 写死 `100,000` CNY；无基准指数（不可选沪深300/中证500等） |
| **交易单位** | **`trade_unit = 1`（1 股，非 A 股 100 股！）** | 100 股（在 M0 Qlib 配置中） | **`trade_unit = 1`（1 股，违反 A 股 1 手 = 100 股！）** |
| **手续费 / 印花税 / 滑点** | 买 0.05%、卖 0.15%、无最低佣金、**无印花税、无滑点** | 示例佣金+最低费，**无印花税、无滑点** | 买 0.05%、卖 0.15%、无最低佣金、**无印花税、无滑点** |
| **A 股 T+1 / 涨跌停 / 停牌 / 复权分红** | 持有 1 日默认满足 T+1；无涨跌停/停牌/分红 | 仅支持工作日合成日历；`strict` 模式明确拒绝 | **无涨跌停校验、无分红送转处理（纯 raw 价）、无成交量参与率上限；多股停牌时 `run_momentum` 必崩溃、`run_valuation` 持仓按 0 估值！** |
| **标准绩效指标 (`backtest_metrics`)** | 仅版本化路径计算（9 项指标） | 仅版本化路径计算（9 项指标） | **未接入 `backtest_metrics`！** 仅输出 `orders/sessions/final_cash/final_equity/return_rate` 5 项 |
| **多回测对比与复现** | 支持（2—8 个版本化 run，可比性校验+导出 JSON） | 支持（双跑复现校验） | **不支持版本化复现，不支持多回测对比** |

---

## 四、绩效指标真实计算核验（`backtest_metrics.py`）

逐行核验 `platform/backend/backtest_metrics.py:16-54`，结论如下：

| 任务书要求指标 | 是否实现 | 公式/实现核验 | 评价 |
| --- | --- | --- | --- |
| 总收益率 (`total_return`) | ✅（版本化路径） | `equity[-1] / initial_cash - 1` | 公式正确；PIT 路径也有 `return_rate` |
| 年化收益率 (`annual_return`) | ✅（仅版本化） | `(equity[-1] / initial_cash) ** (252 / len(equity)) - 1` | CAGR 公式正确，处理了 `<=0` 与 `OverflowError`；**PIT 路径缺失** |
| 基准收益率 / 超额收益率 (`relative_return`) | ❌（伪支持） | `backtest_metrics.py:50`：仅当 `benchmark == 'synthetic_zero_return_series'` 时直接返回 `total_return`，否则返回 `None` (`BENCHMARK_UNAVAILABLE`) | **实质未实现真实基准指数收益与超额收益计算** |
| 最大回撤 (`max_drawdown`) | ✅（仅版本化） | 逐日 `peak = max(peak, current); dd = 1 - current / peak`，包含初始资金作为起始高点 | 公式正确；**PIT 路径缺失** |
| 波动率 (`volatility`) | ✅（仅版本化） | `statistics.stdev(returns) * sqrt(252)`（`ddof=1`） | 公式正确，样本不足 2 天返回 `None`；**PIT 路径缺失** |
| 夏普比率 (`sharpe`) | ✅（仅版本化） | `mean(returns) / stdev(returns) * sqrt(252)`（`rf = 0`） | 简化年化夏普合理，未允许配置无风险利率；**PIT 路径缺失** |
| 索提诺比率 (`sortino`) | ❌ 未实现 | 无代码 | 缺失 |
| 卡玛比率 (`calmar`) | ❌ 未实现 | 无代码 | 缺失 |
| 胜率 (`win_rate`) | ❌ 未实现 | 无逐笔平仓盈亏配对 | 缺失 |
| 盈亏比 (`profit_loss_ratio`) | ❌ 未实现 | 无代码 | 缺失 |
| 换手率 (`turnover_mean`/`total`) | ✅（仅版本化） | 当日成交总额 `sum(abs(shares*price)) / previous_equity` | 合理（双边口径）；**PIT 路径缺失** |
| 交易次数 / 手续费 | ✅ | `len(orders)`、`sum(fee)` | 正确（但无买卖笔数拆解与盈亏归因） |
| 资金曲线 / 回撤曲线 | ✅（部分） | `curve = [{date, equity, drawdown}]`（PIT 路径无 `drawdown` 序列） | 曲线数据真实来源于逐日撮合 |

---

## 五、策略与回测阶段发现的关键缺陷

1. **【P0 缺陷 BT-01】真实多股 PIT 动量回测遇停牌/上市日不同必崩溃（`backtests.py:108-109`）**：
   - `pit_backtest.run_momentum` 调用 `backtests._run_backtest()`，其逐日市值计算 `next(r['close'] for r in series if r['date'] == day)` 假设每只股票在所有交易日均有行；在真实 A 股中只要任意一只股票某日停牌、晚上市或早退市，立即抛出 `StopIteration` 导致回测失败！
2. **【P0 缺陷 BT-02】PIT 估值回测中停牌/退市持仓被按 `0` 元计价导致净值假暴跌（`pit_backtest.py:223-224`）**：
   - `market_value = sum(holdings[symbol] * closes[symbol] for symbol in holdings if symbol in closes and holdings[symbol])`，未保存上一交易日收盘价（last known price），只要持仓股在某日停牌，`symbol not in closes` 就把该持仓市值算作 `0`，净值曲线出现虚假断崖式暴跌与虚假最大回撤！
3. **【P0 缺陷 BT-03】`close_momentum` 多股同日触发买入时资金分配依赖字典遍历顺序（`backtests.py:95`）**：
   - 每次买入消耗 `cash * 0.95`，第一只触发信号的股票吃掉 95% 现金，第二只仅得 4.75%，其余几乎为 0，严重扭曲多股策略收益特征。
4. **【P1 缺陷 BT-04】`valuation_value` 调仓强制全清再买回产生虚假双边手续费与换手率（`pit_backtest.py:201-221`）**：
   - 即使连续两期选出的 `top_n` 标的完全相同，仍全部先卖出（付 0.15%）再立即买入（付 0.05%），导致高换手和无谓磨损。
5. **【P1 缺陷 BT-05】`pit_backtest.fundamental_growth` 仅作装饰字段且重述财报取值反了（`pit_backtest.py:114-125, 239`）**：
   - 仅计算截止日单点快照，不参与回测信号；且对同一报告期的更正/重述公告（同 `report_period`、更晚 `disclosed_at`）因使用严格 `>` 与 `next(...)` 反而丢弃了最新重述值。
6. **【P1 缺陷 BT-06】PIT 回测与版本化/标准指标/对比中心脱节**：
   - PIT 回测无法计算夏普/最大回撤/年化/波动率/换手率，也无法参与多回测对比与参数化初始资金/基准指数设置。
