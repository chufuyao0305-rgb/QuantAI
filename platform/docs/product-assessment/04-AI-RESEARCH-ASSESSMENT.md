# 04 — AI 投研中心与 Agent 执行机制深度评估

> **分析阶段**：阶段 3（只读源码深度审计）
> **核心审计对象**：`analyses.py`、`analysis_prechecks.py`、`workflow_versions.py`、`model_configs.py`、`model_management.py`、`research_budgets.py`、`live_model_budget.py`、`deepseek_evidence.py`、`reports.py`、`engines/tradingagents.py`、`engines/tradingagents_offline.mjs`、`worker.py:30-41, 186-232`

---

## 一、核心定性结论：是否具备真正的多智能体 AI 投研能力？

**结论：否（综合成熟度 L2，其中多智能体核心能力为 L1）。当前平台本质上是“包裹在 TradingAgents 壳层内的单次大模型日线点评工具 + 离线 DAG 演示工作流”，距离专业多智能体 AI 投研系统差距极大。**

| 关键问题 | 源码核实结论 | 源码证据 |
| --- | --- | --- |
| **是否真正集成 TradingAgents 多智能体？** | **仅集成其底层单轮流式会话壳层，未启用任何多智能体角色与工具**。`tradingagents_offline.mjs` 加载了固定 commit `14413379` 的 `createEngine`，但显式传入了空的 `providers: {}` 和空的 `catalog: { agents: [], skills: [] }` | `engines/tradingagents_offline.mjs:153-160` |
| **实际发起几次 LLM 调用？** | **硬性锁死最多 1 次调用**。`deepseekTransport()` 内置断言 `assert.equal(calls.count, 0, 'Live request limit reached')`，只做一次单轮问答，不存在多轮推理、工具回调或辩论循环 | `engines/tradingagents_offline.mjs:131-151` |
| **是否集成 TradingAgents-CN？** | **完全未集成**。仅在 M0 阶段做过一次性独立实验脚本（`experiments/m0/verify_cn_workflow.py`），`platform/backend/` 中无任何 CN 代码或依赖 | `platform/backend/` 全库核查 |
| **自定义 DAG 工作流是否支持在线大模型？** | **不支持**。`analysis_prechecks.py:50-51` 强制要求 `deepseek_live` 模式只能使用内置 `offline-evidence-v2`；所有自定义图工作流仅可运行离线桩（返回固定字符串 `Offline model fixture. Prompt SHA-256: ...`） | `analysis_prechecks.py:50-51`、`workflow_versions.py:76, 134`、`tradingagents_offline.mjs:49-52` |
| **AI 投研看到了哪些金融数据？** | **仅看到单只股票的原始日线 OHLCV 数组**。不包含三大财报、财务指标、估值分位、公司公告、新闻舆情、技术指标、行业对比、量化因子评分或 ML 模型预测 | `worker.py:213-218`、`deepseek_evidence.py:21-23` |

---

## 二、AI 投研 23 项能力逐项评估

| 能力项 | 成熟度 | 源码实现现状 | 关键缺口 |
| --- | --- | --- | --- |
| **LLM Provider 管理与多模型支持** | L1—L2 | `model_configs.py:10-14` 硬编码 `provider: Literal['offline-fixture']`、`model: Literal['contract-fixture-v1']`；真实在线模型在 `live_model_budget.py:8` 与 `tradingagents_offline.mjs:145` 硬编码为 `deepseek-flash` | 无法配置 OpenAI / Anthropic / Qwen / 智谱 / Ollama / vLLM 等多 Provider 与多模型路由，无法为不同角色分配不同模型 |
| **模型连通性检查** | L3 | `model_management.py:7-24` 对 DeepSeek 发起 8 秒超时无重试 `GET https://api.deepseek.com/models` 鉴权检查，不消耗推理 Token | 仅支持 `offline-fixture` 与 `deepseek` |
| **Prompt 管理** | L2 | `workflow_versions.py` 支持发布不可变工作流版本与节点级 `prompt`（上限 2000 字符） | 仅能用于离线工作流桩，无法驱动真实在线大模型；无变量模板校验与 A/B 对比 |
| **Agent 管理与角色分工**（基本面/技术面/新闻/情绪/多头/空头/风控/决策） | **L0—L1** | 无任何内置分析师角色、多空辩论状态机或风控裁决节点；`catalog.agents = []` | 产品定位核心能力完全缺失 |
| **Agent 工具调用与金融数据工具** | **L0** | `providers: {}`；内置 `calc` 工具仅在离线测试桩里被模拟（`mode === 'calc'`），正式运行中未向模型暴露任何行情/财报/资讯/量化查询工具 | AI 无法按需检索数据，只能被动接收静态 JSON |
| **AI 个股深度研究** | L2 | ① `POST /analyses`（预检锁定快照 → 读日线 → 单次 DeepSeek 调用 → 持久化报告）；② `POST /deepseek-evidence`（直接读 8 条日线调 `deepseek_evidence.py`，结果**不入库**仅前端展示/下载） | 仅有单股日线粗浅点评，非“深度研究”；两套入口（异步分析 vs 同步证据）口径与存储割裂 |
| **行业研究 / 市场研究 / AI 投资组合分析** | **L0** | 无对应 API、Prompt、数据组装或前端入口 | 完全缺失 |
| **Agent 执行过程展示与实时进度** | L3 | `044_task_progress` 为 `task_events` 增 `payload`，`worker.py:193-197, 219-225` 与 `workflow_versions.py:123-144` 上报 `step.started`/`step.completed`，前端 3 秒刷新展示节点步骤与起止时间 | 基础设施已具备，但因真实在线分析只有 1 个 `engine` 节点，步骤表仅显示单步，未体现多 Agent 过程；非流式逐 Token 输出 |
| **任务取消、超时与安全隔离** | L4（静态） | `engines/tradingagents.py:25-65` 使用最小环境变量白名单启动子进程，每 0.5 秒检查 `check_live()` 并续租，超时（≤25s）或取消直接 `process.kill()`，输出限制 ≤64KB | 子进程安全隔离与取消治理非常规范，但 25 秒硬超时无法支撑真正的多轮多智能体深度研究 |
| **Token 与费用统计、预算控制** | L3—L4 | 双账本体系：① 工作区级 `research_budgets`（UTC 月预算 + 并发数 `1..4`）；② 全局共享 `live_model_calls`（20 元/上海自然月硬上限，按峰值费率预留后按实际 Token 结算）；`model_management.py:27-63` 提供明细分页查询 | 存在两处计费/预算缺陷（见下文 AI-01、AI-02） |
| **分析结果持久化与历史查询** | L4（静态） | `reports.py` 复用 `task_results`，按工作区+提交人隔离、游标分页、每次读取重算 SHA-256 防篡改（409 `REPORT_INTEGRITY_FAILED`），支持 JSON 导出与审计 | 仅支持 JSON 导出，缺少结构化研报渲染与 Markdown/PDF；`deepseek-evidence` 同步调用结果未持久化 |
| **数据证据溯源、幻觉控制与缺失数据处理** | L2（结构有余、校验不足） | 报告结构强制区分 `facts`/`inferences`/`risks`/`uncertainties`/`recommendation: None`，并在 `facts` 绑定 `snapshot_id` 与 `sha256`；对单股分析缺少行情时拒绝预检 | **单股在线模式无程序化幻觉校验**（自由文本直接塞入 `inferences=[answer]`，不核对 LLM 引用价格/日期是否篡改原始日线；`risks` 直接置空 `[]`）；仅联合选股（`joint_screens.validate_output`）做了 JSON schema + 哈希一致性校验 |

---

## 三、阶段 3 发现的关键源码问题

### 问题 AI-01（P1 — 预算账本脱节）：工作区月预算对真实 DeepSeek 调用形同虚设
- **源码证据**：
  - `platform/backend/analysis_prechecks.py:70` 在 `precheck()` 中将 `values['estimated_amount']` 计算为 `live_budget.maximum_cost(...)`。
  - 但 `analysis_prechecks.py:114` 在 `consume()` 落库预留时却硬编码：`budgets.reserve(db, space, user, key, fingerprint, '0', 'offline-zero-v1')`。
  - `analyses.py:32` 结算时也硬编码 `'0'`。
- **实际影响**：管理员在 `/ai-admin/usage` 配置的工作区月预算额度（`research_budgets.monthly_limit`）对真实 DeepSeek 调用永远记账 `0` 元，无法实现按工作区限额（目前只有全局 20 元 `live_model_calls` 在兜底）。

### 问题 AI-02（P2 — 预留系数过度保守 + Worker 失败不释放）：极易将 20 元共享月额度提前锁死
- **源码证据**：
  - `platform/backend/live_model_budget.py:10, 23-24`：`CONTEXT_TOKENS = 1_048_576`，每次调用按完整 1M 上下文输入预留峰值金额 ≈ **2.10 元/次**（即使实际输入仅 ~500 Token、真实结算仅 ~0.01 元）。
  - `platform/backend/worker.py:30-41`（`run_live`）：调用 `live_budget.reserve()` 后若子进程异常、超时或返回无效用量，**从未调用 `live_budget.release()`**（`release` 仅在 `app.py:726` 同步证据接口调用）。
- **实际影响**：虽然出于“防止服务商已计费”采取了保守策略，但在 20 元月上限下，**仅需 9 次超时或失败的 Worker 任务即可将全局共享月预算彻底锁死至月底**；且并发超过 9 个在途请求也会立即报 `LIVE_MODEL_BUDGET_EXCEEDED`。

### 问题 AI-03（P1 — AI 幻觉与输出结构未做程序化核验）
- **源码证据**：`platform/backend/analyses.py:48-57`、`engines/tradingagents_offline.mjs:48`。
- **实际影响**：单股 `deepseek_live` 仅在提示词中口头要求“区分观察/解读/风险/不确定性、引用日期、不编造上下文”，但既未要求 JSON 结构化输出，也未在服务端校验 LLM 输出中提及的日期、收盘价、涨跌幅是否与输入 `bars` 一致；报告最终把整段自由文本放进 `inferences`，`risks` 恒为空数组 `[]`。

### 问题 AI-04（P2 — 跨语言子进程重投入、低产出）
- **源码证据**：`engines/tradingagents.py`、`engines/tradingagents_offline.mjs`、`release_bundle.py:80-108`。
- **实际影响**：为维持固定 commit 的 Node TradingAgents 产物，平台引入了 Node.js 22 运行时、201 个 npm 锁包、启动时逐文件 Git blob SHA-1 核验以及发布包构建复现机制，但实际在运行时仅用它向 `https://api.deepseek.com/chat/completions` 发了一次普通流式 HTTP POST（完全可以用后端已有的 `httpx` 实现，或者真正启用 TradingAgents 的多 Agent/工具生态才能配得上这套运维成本）。
