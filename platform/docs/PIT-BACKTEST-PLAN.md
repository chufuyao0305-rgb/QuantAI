# 严格历史时点回测（PIT）实施计划

授权：D-047（2026-12-16），用户明确「智兔可先用免费档、可用于回测，其余由我定」。已用 `experiments/m0/zhitu_fundamentals_probe.py` 实测数据可用。

## 数据能力（已实测）

| 数据 | 接口 | 时点依据 | 实测 |
| --- | --- | --- | --- |
| 全市场目录 | `/hs/list/all` | 上市日期（`/hs/instrument/{code}` 的 `od`）作历史成分 | 可用 |
| 日线（不复权） | `/hs/history/{code}/d/n` | `available_at` = 下一交易日开盘 | 现有 `zhitu_online.py` 已接 |
| 日线（后复权） | `/hs/history/{code}/d/br` | 含未来除权，仅作参考，不作时点口径 | 已接 |
| 利润表 | `/hs/fin/income/{code}` | `jzrq` 报告期 + `plrq` 披露日期 | 158 行，历史自 1991 |
| 资产负债表 | `/hs/fin/balance/{code}` | `jzrq` + `plrq` | 132 行，历史自 1990 |
| 现金流量表 | `/hs/fin/cashflow/{code}` | `jzrq` + `plrq` | 135 行 |
| 财务指标 | `/hs/gs/cwzb/{code}` | 仅 `date` 报告期，披露时点需 join 财报 `plrq` | 4 行季度 |

## 范围决策（我定，不再回问）

1. **有界宇宙**：免费档全市场逐证券拉历史+财报请求量过大。第一版宇宙为**工作区内选定的证券子集**（或固定小样本，如沪深 300 成分），`/hs/list/all` 仅用于证券目录与上市日期，不批量拉全市场。
2. **请求预算**：每个「时点数据准备」任务请求数 = 1（list，可选）+ N ×（1 日线 raw + 3 财报 + 1 cwzb），N = 宇宙大小，设上限（默认 N ≤ 50），沿用「不自动重试、无重定向、失败即拒绝」的既有约束。
3. **时点口径**：
   - 价格因子：不复权 `raw` 日线，`available_at` = 下一交易日 09:30；后复权 `br` 仅存参考。
   - 基本面因子：财报用 `plrq ≤ T` 的最新一条（同一 `jzrq` 若多次披露取最新 `plrq`）；`cwzb` 指标按报告期 `date` 对齐到对应财报 `plrq`。
4. **历史成分**：回测日 T 的宇宙只含「上市日期 ≤ T」的证券，杜绝幸存者偏差。

## 阶段

- **P1 数据层**：有界智兔时点拉取器（日线 raw + 三大表 + cwzb）+ 时点快照契约（`available_at` / `disclosed_at`）+ 存储迁移。✅ 已完成（2026-12-16）：`zhitu_fundamentals.py`、`pit_data.py`、迁移 040；离线 10 项 + 真实冒烟 + 迁移往返 + store 落库回读均通过。
- **P2 引擎层**：真实宇宙成分选择（上市日期 as-of）+ 无前视因子计算（量价因子 + 披露对齐的基本面因子）+ 现有 `close_momentum` 回测切到真实时点数据，输出 `mode` 与 restrictions 正确标注。✅ 已完成（2026-12-16）：`pit_backtest.py`（load/bars_for_strategy/run_momentum/fundamental_growth）、`backtests.submit` 支持 `engine='pit'`、`worker` 增 `pit` 分支；离线 15 项 + 真实端到端冒烟通过。
- **P3 集成验收**：回测表单接数据源/宇宙选择、时点泄漏注入测试（未披露财报不可用、上市前不可入选、除权跳空已标注）、迁移往返、隔离完整回归与浏览器。🔶 开发已完成（2026-12-16）：`app.py`/`worker`/`pit_data.submit|result`/迁移 041、前端回测表单 `pit` 引擎+数据集准备/选择；隔离验证（离线 15 + 回归 61 passed/2 skipped + 真实端到端 + typecheck/build + 迁移往返）通过。完整 `check.ps1`（271+ 后端 + 14 浏览器）作为阶段验收单独执行。

## 已知限制（随 restrictions 标注）

- 不复权行情在除权日有价格跳空，标注 `raw_price_corporate_action_gap_unmodeled`（复权因子 qfq/hfq 已随数据集保存，供后续点式复权，第一版回测仍用不复权）。
- 行情来源为腾讯公开爬取，标注 `scraped_public_unlicensed`（D-048），仅限本机个人评估。

## 数据源升级（D-048，2026-12-16）

- 日线：智兔 366 天限制 → **腾讯公开日线**（`astock_market.tencent_daily`，全历史分页、含退市股、不复权/qfq/hfq）。
- 复权因子：新增新浪 qfq/hfq，随数据集 `adjust_factors` 字段保存。
- 财报：仍智兔（`plrq` 披露日期主口径）。
- 估值与退市日（D-049 已接入）：baostock 在 Qlib 环境子进程中运行（`engines/baostock_process.py`），数据集 `schema_version=2` 增 `valuations.parquet`（PE/PB/PS/PCF TTM、换手、停牌/ST，`available_at` 取当日 15:00），宇宙行的上市日缺失时取 baostock `ipoDate`、退市日取 `outDate`，回测在退市日之后不再取该股行情。TTM 口径的披露基准未逐期核对，标注 `valuation_ttm_disclosure_basis_unverified`。旧 v1 数据集照常可读。
- `cwzb` 无独立披露日期，依赖与财报报告期对齐，标注 `INDICATOR_DISCLOSURE_INFERRED_FROM_STATEMENTS`。
- 上市日期来自 `/hs/instrument`，免费档是否含退市证券需核实，历史成分仅覆盖可查到的证券，标注 `UNIVERSE_COVERAGE_BOUNDED`。

## 估值价值因子（D-050，2026-12-16）

- 策略 `valuation_value`：上一交易日 baostock 估值横截面，低值优先，等权 top_n，每 hold_days 调仓；仅 PIT 引擎。
- `pit_backtest.valuation_as_of` / `run_valuation`；结果含 `valuation_signal` 快照。
- 前端策略页可创建估值策略；回测页在 `engine=pit` 时可选。