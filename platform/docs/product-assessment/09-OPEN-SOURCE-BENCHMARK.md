# 09 — 9 个本地参考项目定向对标分析

> **分析阶段**：阶段 7（只读源码与 LICENSE 核查）
> **核查范围**：`E:\self\QuantAI\references\` 全部 9 个只读项目（所有定位、能力、技术栈与许可证均以本地仓库真实 `LICENSE`、`pyproject.toml`/`package.json`、`README.md` 与源码目录为准，未凭项目名猜测）。

---

## 一、9 个本地参考项目全景与许可证合规核查总表

| # | 项目目录 | 实际定位（核实源码后） | 核心技术栈 | 许可证（以本地 LICENSE 为准） | 商业产品代码复用红线 |
| --- | --- | --- | --- | --- | --- |
| 1 | `qlib` | 微软 AI 量化研究平台（PIT 数据、Alpha158/360 因子、20+ ML/DL 模型、组合优化、TopkDropout/高频回测、Rolling 训练、RD-Agent 联动） | Python 3.8–3.12、LightGBM/PyTorch、Cython、MLflow | **MIT** | ✅ 可直接作为依赖包集成与按 MIT 复用 |
| 2 | `TradingAgents` | Tauric Research 原版 Agentic 投研框架（v1.0.2）：主 Agent 自主规划 + 4 专家子 Agent（权益/宏观/量化/风控）+ 15+ Markdown Skill + 数据/计算工具 + 引用溯源 | TypeScript / Node ≥22 / Bun | **Apache-2.0** | ✅ 可合规集成与二次开发（需保留版权声明） |
| 3 | `TradingAgents-CN` | 面向 A 股的多智能体研究与 AI 助手系统（v3.0.1）：LangGraph 多角色辩论、自然语言选股、分厂商 LLM 限速、SSE/WS 推送、模拟交易 | Python (FastAPI + LangGraph + MongoDB + Redis) + Vue 3 | **混合授权**：`tradingagents/` 等为 **Apache-2.0**；`app/`、`frontend/`、`core/` 为 **专有源码可见（禁商用/禁再分发）** | ⚠️ **红线**：严禁复制/集成 `app/`、`frontend/`、`core/`；若参考 `tradingagents/` 须剥离其中对 `app.*` 的反向耦合导入 |
| 4 | `OpenBB` | Open Data Platform（ODP）统一金融数据接入与多端分发层（Python SDK / FastAPI REST / MCP Server / Workspace），Provider 插件契约体系 | Python 3.11–3.14、FastAPI、Pydantic、Provider Extensions | **Apache-2.0** | ✅ 可借鉴/复用其统一 Provider 契约与 MCP/REST 架构 |
| 5 | `akshare` | 开源中国及全球财经数据 Python 接口库（~950 接口），覆盖 A/港/美股、财报、宏观、基金、期货、期权、新闻、舆情，配套 `aktools` MCP/HTTP | Python ≥3.11.5、pandas/requests | **MIT**（仅库代码 MIT；上游网站数据条款须自担） | ⚠️ 可作为个人/研究级数据源插件；**不可视为商业再分发授权数据源** |
| 6 | `a-stock-data` | 面向 AI 编程助手的 **A 股 16 层全栈数据 Skill 工具包**（106 端点、37 数据源、零鉴权为主、含主备源降级与防封限流、复权因子/财报/公告/停复牌/ST/交易日历/打板/两融/宏观/指数） | Markdown Skill + 内嵌 Python（requests/mootdx/baostock） | **Apache-2.0**（声明“分发代码而非数据”） | ⚠️ 代码可参考多源降级与 A 股坑点清单（如科创板成交量单位、腾讯后复权修复）；生产商用需逐源核查上游条款 |
| 7 | `global-stock-data` | 面向 AI 编程助手的 **美股与全球市场 18 层数据 Skill 工具包**（60+ 端点、28 数据源：SEC EDGAR、CBOE 期权/VIX、FINRA 做空、BLS 宏观、BIS/ECB/Fed 利率、港美 K 线备胎），内置 **S/B/C/D/Excluded 源合规分级表** | Markdown Skill + 内嵌 Python（纯 `requests`） | **Apache-2.0**（声明仅 Tier-S 可商用再分发） | ✅ 极高价值：其**数据源合规分级（S/B/C/D）治理模型**与美股/港股/全球宏观 Tier-S 接入代码可直接借鉴 |
| 8 | `tick-stock-panel` | 自托管 A 股量化研究工作台（TSP）：多源插件化行情/扩展表、Polars 1.44 + DuckDB + Numba 高性能计算内核、因子挖掘、策略/回测/盘中监控/模拟盘、Open API + MCP、Page Pack SDK | Python 3.11–3.12 (FastAPI + Polars + DuckDB) + React 18 | **分层授权**：工作台宿主（`backend/app`、`frontend`）为 **MIT**；本地 `packages/tivelo-*`（`contracts`/`data`/`extensions`/`market-cn`）为 **PolyForm-Noncommercial-1.0.0 AND MIT**；`tivelo-backtest` 为独立分发包；`Tivelo Pro` 为闭源商业签名扩展 | ⚠️ **红线**：严禁将 `tivelo-*`（非商用限制）及闭源 `Tivelo Pro` 引入商业产品；可参考/借鉴 MIT 宿主工作台（Polars+DuckDB 架构、A 股涨跌停/交易时间规则、SSE、MCP 网关、前端交互设计） |
| 9 | `daily_stock_analysis` | 基于 AI 的多市场（A/港/美/日/韩/台/澳）自选股每日自动分析与「决策仪表盘」推送系统（多源行情回退、20 种 Agent 策略问股、市场阶段/结构 Prompt 护栏、企微/飞书/TG/Slack/邮件通知、Markdown 转图） | Python 3.10+ (FastAPI + 多 LLM + 多源 Fetcher) + WebUI | **MIT** | ✅ 可直接按 MIT 复用多源回退 Fetcher、通知渠道适配器（企微/飞书/邮件）、Prompt 护栏与决策仪表盘报告模板 |

---

## 二、QuantAI 与 9 个参考项目核心能力矩阵对标

| 评估维度 | QuantAI 当前水平 | 对标标杆项目 | QuantAI 领先/优势点 | QuantAI 明显落后差距 |
| --- | --- | --- | --- | --- |
| **1. 平台治理、多租户、安全与审计** | **L4**（PostgreSQL RBAC、CSRF、幂等键、乐观锁、全量审计链、备份演练与升级锁、账本哈希链） | `tick-stock-panel`（单密码）、`daily_stock_analysis`（轻鉴权）、`TradingAgents-CN`（RBAC） | **QuantAI 在企业级安全、审计可追溯、数据篡改校验与账本完整性工程上全面领先所有 9 个参考项目** | 仅个别细节（如 `application_backup` 全库 `LOCK TABLE SHARE` 阻塞写、定时调度限 `admin`）需打磨 |
| **2. 金融数据中心（A 股覆盖与高性能存储）** | **L2**（仅单股拉取、Parquet 全量读内存、无 DuckDB/Polars、无全市场日更/资金流/公告/指数基准） | `OpenBB`（Provider 架构）、`tick-stock-panel`（Polars+DuckDB+快照发布）、`a-stock-data`（37 源 16 层降级）、`akshare` | 有显式数据源合规声明（`source_compliance.py`）和 PIT 目录设计 | 缺少全市场同步、多源自动降级、Polars/DuckDB 列式引擎、A 股复权应用、板块/资金流/财报三表/宏观与合规分级表（`global-stock-data` S/B/C/D） |
| **3. AI 投研与多智能体协同** | **L2**（单次 DeepSeek 调用，强锁 1 次、无工具调用、无多 Agent 辩论） | `TradingAgents`（真多 Agent Loop + Skill + 引用溯源）、`TradingAgents-CN`（A 股辩论 + LLM 分厂商限速）、`daily_stock_analysis`（20 策略问股 + 护栏 + 决策仪表盘） | 有严格的预检闸门、预算上限、证据边界与禁止投资建议合规声明 | 远未发挥已引入的 `TradingAgents` 真实能力；无工具调用、无多角色辩论、无幻觉校验、无实时 SSE 进度 |
| **4. 量化研究与因子/ML 体系** | **L2**（Qlib 仅跑合成 `SYNTH_*` + 4 个写死特征 + 单一 LightGBM） | `qlib`（Alpha158/360、20+ 模型、IC/分层分析、Rolling、组合优化）、`tick-stock-panel`（Polars+Numba 因子挖掘与参数网格共享面板提速 68%） | 训练时间切分防泄漏、版本化实验与复现对比设计极规范 | 未接入真实 A 股数据、无因子库/因子检验/多模型/超参网格/模型评估图表 |
| **5. 策略研发与专业回测引擎** | **L2**（3 套割裂引擎、不复权、1 股成交、无涨跌停/印花税、停牌崩溃或归零） | `tick-stock-panel`（A 股 T+1/涨跌停/费用/滑点/动态复权/参数网格）、`qlib`（TopkDropout 组合回测与超额归因） | 有 3 引擎框架、版本化复现对比及 `backtest_metrics` 指标模块 | 缺统一可信的 A 股撮合引擎、缺自由组合策略 DSL/规则编辑器、缺 AI 辅助策略研发 |
| **6. 模拟交易、监控预警与通知推送** | **L2**（`paper.py` 账本哈希链极强，但硬编码 `SYNTH_0..3`；仅站内通知） | `tick-stock-panel`（策略绑定模拟盘、盘中异动监控、飞书/弹窗/语音通知）、`daily_stock_analysis`（企微/飞书/TG/Discord/Slack/邮件 + 定时复盘） | `paper.py` 账本防篡改、FIFO T+1、参与率容量与原子再平衡确认达到准金融级 | 无法交易/监控真实 A 股、无策略自动触发模拟下单、无外部多渠道通知 |
| **7. AI + 量化深度融合** | **L1—L2**（AI 看不到财报/因子/模型/回测；联合选股强制复述阴阳线） | `tick-stock-panel`（AI 助手经 MCP/Tool 查本地行情/起草策略/跑回测且展示工具调用记录）、`OpenBB`（MCP + Copilot） | 隔离确定性计算与 LLM 文本的“防篡改”设计理念非常正确 | 缺少把 QuantAI 自身数据/因子/回测暴露为只读 Tool/MCP 供 AI 调用的能力，缺少 AI+量化联合研报与分歧解释 |

---

## 三、关键对标启示（QuantAI 真正该学什么、该守住什么）

1. **必须坚决守住 QuantAI 自身的差异化护城河**：
   - 在全部 9 个参考项目中，**没有任何一个项目像 QuantAI 这样把企业级多租户 RBAC、审计日志、数据篡改校验、账本哈希链、备份恢复演练和合规免责做到如此完整**。因此绝对不能推倒重来，而应以 QuantAI 现有治理底座为骨架，**“换心脏、通血脉”**——把合成股核心替换成真实金融数据仓 + 专业回测/因子/多智能体引擎。
2. **最值得借鉴的四大外部范式**：
   - **OpenBB + `a-stock-data` + `global-stock-data`**：采用统一 Provider 契约 + 多源主备降级 + 明确的数据源合规分级（Tier S/B/C/D）；
   - **`tick-stock-panel`（MIT 宿主架构思路）**：采用 **Polars + DuckDB + Parquet 分区** 替换内存全量加载，实现高速因子计算、面板复用和统一 A 股交易规则；通过 **内部只读 Tool / MCP** 把本地行情、策略、回测开放给 AI 助手；
   - **`TradingAgents`（Apache-2.0）+ `daily_stock_analysis`（MIT）**：激活真实多 Agent 工具调用、研究 Skill 与多渠道推送（企微/飞书/邮件）；
   - **`qlib`（MIT）**：从“4 特征合成玩具封装”升级为直连真实 A 股 PIT 仓的标准 Qlib 管道（Alpha158、IC/IR 检验、多模型、Rolling 训练）。
