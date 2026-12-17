# 02 — 全量功能清查与成熟度清单（最终校准版）

> **分析阶段**：阶段 1 初建 → 阶段 8 最终校准（与阶段 2—7 源码深度审计结果及 `14-MATURITY-SCORECARD.md` 100% 对齐）
> **清查原则**：区分“真实 A 股可用”与“仅限合成 `SYNTH_*` 演示可用”；静态分析阶段最高评定 `L4`（不得评 `L5`）。

---

## 一、14 大核心模块功能与成熟度校准矩阵

| # | 核心模块 | 主要前端路由 | 核心后端文件 | 真实 A 股状态 | 合成演示状态 | 成熟度 | 关键源码证据与阻塞缺陷 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | **综合工作台** | `/dashboard` | `app.py`、`tasks.py` | 局部（健康/计数卡片） | 局部 | **L2** | `extra.tsx:102-188`；缺市场概览/策略净值/预警可视化图表 |
| 2 | **市场行情与个股详情** | `/market/quotes`、`/market/watchlists`、`/stocks/:id` | `app.py`、`market_reference.py`、`zhitu_*.py`、`stock_research.py` | **有严重 Bug**（日线/实时可看，财报/资讯永久失效） | 可用 | **L2** | `DC-02`（`market_reference.py:145` 裸码 vs `stock_research.py:11`/`extra.tsx:388` 后缀正则）；自选页实为历史快照包装；缺交互 K 线与技术指标图；`snapshots.manage` 拦阻 `viewer` |
| 3 | **智能选股与联合选股** | `/screening/rules`、`/screening/joint`、`/screening/runs/:id` | `screens.py`、`joint_screens.py` | **未接通**（仅单股快照，无全市场选股） | 可用（伪融合） | **L1—L2** | `screens.py:41` 仅 2 参数；`joint_screens.py:229-234` 强迫 AI 标签等于末日阴阳线；预检预算漏乘 `candidate_limit`（`IQ-01`） |
| 4 | **AI 投研中心** | `/ai-research/new`、`/runs*`、`/workflows` | `analyses.py`、`analysis_prechecks.py`、`deepseek_evidence.py`、`engines/tradingagents_offline.mjs`、`workflow_versions.py` | 单股单次 DeepSeek 点评可用（仅看日线） | 离线桩可用 | **L2** | 非真多智能体（`providers:{}, catalog:{agents:[],skills:[]}` 且硬锁 1 次调用）；自定义图仅离线桩；`AI-02`/`AI-03` 预算计数缺陷；无幻觉校验 |
| 5 | **量化研究中心** | `/quant/datasets`、`/factors`、`/experiments`、`/models` | `datasets.py`、`trainings.py`、`engines/train_local.py`、`engines/qlib_local.py` | **未接通（0%）** | Qlib LightGBM 可用 | **L2** | 锁死 `SYNTH_*` 合成股与 4 固定特征；直接 `sys.path` 依赖 `experiments/m0`；`versioned_runs.py:23` 硬编码 Windows venv；缺因子库与 IC/分层检验 |
| 6 | **策略中心** | `/strategies`、`/strategies/:id` | `strategies.py`、`strategy_versions.py` | 仅 2 个 PIT 模板可用（有严重缺陷） | 3 个固定模板可用 | **L2** | 仅支持 3 种枚举模板，无自由规则编辑器/DSL/AI 辅助策略；`fundamental_growth` 增速字段装饰化且重述方向反（`BT-05`） |
| 7 | **回测中心** | `/backtests*` | `backtests.py`、`pit_backtest.py`、`prediction_backtests.py`、`backtest_metrics.py`、`comparisons.py` | **存在金融正确性硬伤** | 预测回测与对比可用 | **L2** | 3 套割裂引擎；PIT 裸价不复权、1 股成交、无涨跌停/印花税/滑点；`BT-01` 停牌 `StopIteration` 崩溃；`BT-02` 停牌市值归零；PIT 未接入对比体系 |
| 8 | **投资组合** | `/portfolios*` | `portfolios.py` | **未接通（0%）** | 原子再平衡可用 | **L2** | 硬编码 `SYMBOLS=('SYNTH_0'..'SYNTH_3')`；显式 `NO_INDUSTRY_DATA`；无行业/风格/相关性/风险归因 |
| 9 | **模拟交易** | `/paper/accounts*`、`/orders`、`/ledger` | `paper.py` | **未接通（0%）** | 账本级工程完备 | **L2**（账本底座 L3） | 账本哈希链/Decimal/FIFO T+1/容量限制设计极佳，但锁死 `SYNTH_0..3` 与 48 日人工步进，无策略自动触发 |
| 10 | **资讯与舆情** | `/news`、`/news/topics` | `news_alerts.py`、`public_news.py` | 公开新闻/公告可导入与主题聚合 | 离线样本可用 | **L2** | 受 `DC-02` 影响个股页关联失效；无巨潮全量公告与 AI 舆情情感/事件提取；与预警共用巨石组件且双重权限嵌套 |
| 11 | **监控预警** | `/alerts/rules`、`/alerts/history` | `news_alerts.py` | **未接通（0%）** | 合成账户阈值可用 | **L1** | `instrument` 硬编码 `Literal['SYNTH_0'..'SYNTH_3']` 且强绑 `paper_accounts`；无真实行情/策略/风险预警与外部推送通道 |
| 12 | **研究报告中心** | `/reports`、`/reports/:id` | `reports.py`、`analyses.py` | 单股文本报告可查/验签/下载 | 可用 | **L3** | SHA-256 完整性校验与下载完备；缺结构化多维联合研报、PDF/Word 导出与版本对比 |
| 13 | **金融数据中心** | `/data/sources`、`/syncs`、`/snapshots` | `data_sources.py`、`pit_data.py`、`zhitu_*.py`、`parquet_store.py` | 单股拉取与 PIT 准备可用（有 P0 缺陷） | Fixture 可用 | **L2** | `DC-01` Worker 事务锁内超时崩溃；`DC-03` 绕过权限/开关；`DC-04` 多股增量失效；无全市场日更与 DuckDB/Polars |
| 14 | **平台管理、AI 管理与任务中心** | `/ai-admin/*`、`/tasks*`、`/settings/*` | `auth.py`、`rbac.py`、`tasks.py`、`task_schedules.py`、`application_backup.py`、`maintenance.py` | 生产级治理底座可用 | 可用 | **L3—L4** | 多租户 RBAC、CSRF、审计、备份演练与升级锁领先同类项目；待修：单并发 Worker、调度仅限 `admin`、`check.ps1` 遗漏 9 测试文件 |

---

## 二、已确认设计边界 vs 成熟平台缺口区分

根据 `platform/docs/02-PRODUCT-REQUIREMENTS.md`、`13-DECISIONS.md` 与 `BETA-RELEASE-NOTES.md`：
- **刻意保留的合规/阶段边界（不应误判为 Bug）**：
  1. 仅限研究辅助，禁止输出“买入/卖出/持有”直接投资建议（`recommendation=None`）；
  2. 当前阶段聚焦 A 股（`HK`/`US` 在偏好页显式置灰）；
  3. 仅支持模拟交易，不接入实盘券商自动交易接口；
  4. 外部通知渠道在 Beta 阶段明确仅开放站内通知（但要走向成熟平台，闭环 E 必须补齐企微/飞书/邮件等推送）。
- **必须修复的真实缺陷与核心能力缺口（不可归咎于阶段边界）**：
  1. 已声称支持的真实 A 股个股财务/资讯链路因 `DC-02` 完全失效；
  2. 已声称支持的 PIT 数据准备与回测存在 `DC-01` 锁超时、`BT-01` 停牌崩溃、`BT-02` 停牌市值归零、裸价不复权、1 股成交等金融级错误；
  3. AI 投研、量化研究、策略回测、组合与模拟交易仍陷在 `SYNTH_*` 合成孤岛与空壳集成中，距离真正的“AI + 量化投研平台”核心价值尚有代差。
