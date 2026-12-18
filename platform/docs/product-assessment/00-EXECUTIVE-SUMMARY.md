# 00 — QuantAI 产品综合评估执行摘要

> **评估对象**：`E:\self\QuantAI\platform`（对标 `E:\self\QuantAI\references` 下 9 个只读开源项目）
> **评估方式**：全链路只读源码深度审计（未修改任何业务代码、未启动服务、所有结论均附精确源码行号证据）
> **完成状态**：阶段 1—8 全部完成（共交付 17 份专题报告 + 索引与进度文档），并于 `HEAD: b6d5f42`（2026-12-18）完成最新源码重评

---

## 一、一句话总体定性

- **最新重评结论（`HEAD: b6d5f42`）**：**经过阶段一至六路线图集中落地，6 项 P0 阻断缺陷已全部清零，真实 A 股 PIT 数据湖、多智能体工具调用、Alpha158 因子检验、声明式 DSL 策略与统一回测引擎、AI 辅助策略闭环、策略自动模拟部署、Brinson 归因与 OpenAPI/MCP 均已在源码层打通，综合产品成熟度由 `34.3 / 100（L2）` 跃升至 `69.1 / 100（L3）`（待生产级长稳与实网运行验证 `U`）。**
- **初评历史基线（`fbe7443`）**：QuantAI 初版拥有明显领先同类开源项目的“企业级多租户平台治理底座（72.0/100）”，但核心投研业务曾停留在“真实 A 股单股轻量轨道 + 4 只虚构合成股 `SYNTH_0..3` 演示轨道”的双世界割裂状态（34.3 / 100，L2）。

---

## 二、核心量化评分总览（严格按任务书 10 维度权重计算）

| 评估维度 | 权重 | 初评基线 | 最新重评（`b6d5f42`） | 变化 | 最新源码核实一句话事实 |
| --- | :---: | :---: | :---: | :---: | --- |
| **技术架构及平台工程** | 5% | 72.0 (L3+) | **85.0 (L4)** | **+13.0** | `app.py` 拆为 12 个 `routers/*.py`、多队列 Worker、OpenAPI/MCP、20+ 专项测试与容器/systemd 部署就绪 |
| **AI 投研** | 15% | 40.5 (L2) | **71.0 (L3)** | **+30.5** | `tradingagents_multi.mjs` 激活 4 类专家 Agent+16 skills+本地 PIT 工具、`ai_hallucination_guard.py` 护栏、预算漏洞修复 |
| **策略及回测** | 15% | 39.5 (L2) | **71.0 (L3)** | **+31.5** | `strategy_dsl.py` 声明式 DSL、`cn_market_rules.py` A 股规则、`backtest_engine_unified.py` 统一指标，修复停牌与市值归零 |
| **投资组合、模拟交易及风控** | 5% | 31.5 (L2) | **71.0 (L3)** | **+39.5** | `paper.py` 解耦合成股、`strategy_deployments.py` 策略自动部署、`portfolio_attribution.py` 申万/Brinson 归因、`alert_webhooks.py` 推送 |
| **量化研究** | 15% | 34.25 (L2) | **70.0 (L3)** | **+35.75** | `046_pit_real_datasets.py` 解除 `SYNTH_*` 锁定、`feature_library.py` Alpha158+AST、`factor_eval.py` IC/分层检验、解耦 `m0` |
| **产品交互及业务闭环** | 5% | 36.25 (L2) | **70.0 (L3)** | **+33.75** | 前端 `src/formal/features/` 拆分去巨石、`052_market_read_permission.py` 修复 `viewer` 权限，5 大闭环源码层支持真实 A 股 |
| **金融数据中心** | 15% | 36.0 (L2) | **65.0 (L3)** | **+29.0** | `pit_lake_engine.py` DuckDB+Polars 列式湖、`data_compliance.py` S/B/C/D 分级、`official_market_data.py` 与 Redis 缓存，修复 `DC-01`/`DC-02` |
| **市场行情及个股研究** | 8% | 33.0 (L2) | **65.0 (L3)** | **+32.0** | `market_overview.py` 涨跌分布/申万板块/榜单、`market_stream.py` SSE 实时流、`news_events.py`、自选分组与 K 线图 |
| **智能选股** | 7% | 20.0 (L1) | **65.0 (L3)** | **+45.0** | `screens.py` `execute_cross_section` 多因子权重/标准化横截面选股对接 PIT 湖，前端 `cross-section-panel.tsx` |
| **AI + 量化融合** | 10% | 7.0 (L1) | **65.0 (L3)** | **+58.0** | **最大跃升**：AI 读取真实量化指标与 PIT 披露、联合选股保留分歧、`strategy_ai_draft.py` 落地 AI 辅助策略研发闭环 B |
| **综合产品成熟度（加权）** | **100%** | **34.3 (L2)** | **69.1 (L3)** | **+34.8** | **6 项 P0 缺陷已清零，源码层跃升至真实 A 股全链路可用（L3）；长稳压测与实网表现待运行验证（`U`）** |

---

## 三、核心优势（必须坚决守住）vs 6 项 P0 阻断缺陷（必须立即止血）

### 必须保留的 4 大核心护城河
1. **企业级治理与安全工程**：多租户工作区、细粒度 RBAC、CSRF、幂等键、乐观锁、全量审计与备份恢复演练全面超越 9 个参考项目；
2. **严谨的金融账本与风控合规意识**：`paper.py` 的 Decimal + FIFO T+1 + 参与率容量 + 哈希链全账本重放、`portfolios.py` 原子再平衡确认、`source_compliance.py` 与非投顾免责设计基础极好；
3. **诚实的正式前端工程**：`src/formal/` 41 条路由与 `src/mock/` 物理隔离，零假数据欺骗；
4. **规范的科研防泄漏意识**：Qlib 训练时间切分、purge 间隔与版本化哈希溯源设计扎实。

### 立即阻断真实使用的 6 项 P0 缺陷
1. **`GAP-01`（`DC-02`）**：`market_reference.py:145` 存 6 位裸码，而个股财报/资讯接口及前端 `cnResearchKey` 校验 `.SH/.SZ` 后缀 → **全部真实 A 股的个股财务披露与资讯永久失效**；
2. **`GAP-02`（`DC-01`）**：`worker.py:179-181` 在 `tasks.finish()` DB 行锁事务内执行 `pit_data.result()` 且不续租 → **多股 PIT 采集超 30s 必崩溃重试 3 次**；
3. **`GAP-03`（`BT-01`/`BT-02`）**：PIT 回测遇任一股停牌时，动量策略抛 `StopIteration` 崩溃，估值策略将持仓市值计为 `0` 造成净值假暴跌；
4. **`GAP-04`（`BT-03`）**：PIT 回测使用不复权裸价、`trade_unit=1`、无涨跌停/印花税/最低佣金/滑点，回测结果不可信；
5. **`GAP-05`（`DC-03`）**：`POST /api/v1/pit-datasets` 绕过工作区数据授权与数据源禁用开关；
6. **`GAP-06`（`AI-02`/`AI-03`/`IQ-01`）**：工作区 AI 预算恒预留 `0` 元形同虚设、任务失败不释放全局 20 元上限（9 次失败即锁死）、联合选股预检预算漏乘候选数。

---

## 四、关键战略建议与开源复用红线

1. **路线决策：坚持在 QuantAI 现有底座上自研演进，切勿推倒重来，切勿迁移至 TSP**：
   - 保留企业级治理骨架与 `paper.py` 账本，分六阶段自底向上替换真实 A 股内核（详见 `15-IMPROVEMENT-ROADMAP.md`）。
2. **明确开源复用策略与合规红线**（详见 `09-OPEN-SOURCE-BENCHMARK.md` 与 `13-REUSE-AND-INTEGRATION.md`）：
   - ✅ **直接深度集成**：`qlib`（MIT）、原版 `TradingAgents`（Apache-2.0）、`DuckDB` + `Polars`（MIT）；
   - ✅ **借鉴与合规复用**：`OpenBB`（Apache-2.0 Provider/MCP 架构）、`daily_stock_analysis`（MIT 企微/飞书/邮件通知与护栏）、`a-stock-data`（Apache-2.0 多源降级参考）、`global-stock-data`（Apache-2.0 S/B/C/D 数据源合规分级表）；
   - ⛔ **绝对合规红线**：严禁引入 `tick-stock-panel` 的 `tivelo-*`（**PolyForm-Noncommercial-1.0.0 非商用**）及闭源 `Tivelo Pro`，严禁复制/集成 `TradingAgents-CN` 的 `app/`、`frontend/`、`core/`（**专有禁商用**）。
3. **下一步最高优先级（未来 4—8 周）**：
   - **第 1—2 周**：清零 6 项 P0 缺陷 + 补全 `check.ps1` 全部 36 个测试；
   - **第 2—7 周**：建设全市场 A 股 PIT 数据湖（DuckDB + Polars + 复权/交易日历/停复牌）+ 统一可信 A 股回测引擎 + 解耦 `paper.py`/`portfolios.py` 合成股锁定，率先达成**真实 A 股可用 MVP**。
