# 开源项目研究与复用方案

基线记录：2026-12-12；研究补齐：2026-12-13（Asia/Shanghai）。范围：目标调用链、数据与平台业务、复用方案和根许可/依赖；不是全仓许可证审查、安全审计或运行验证。所有路径均相对工作区根目录。

## 版本基线

以下为本次 `git rev-parse HEAD` 结果；六仓库 `git status --short` 均未输出变更。后续研究绑定这些版本；更新参考项目须重新核实受影响结论。

- AKShare：`59d6666ce4c271f904b84667b2c8905f239b6e56`；origin：`https://github.com/akfamily/akshare.git`。
- daily_stock_analysis：`89c1c584c3cf06d37a2715cacfe222268346f418`；origin：`https://github.com/ZhuLinsen/daily_stock_analysis.git`。
- OpenBB：`97d575ea360144bafb71e986040f27f9df5d6cef`；origin：`https://github.com/OpenBB-finance/OpenBB.git`。
- Qlib：`8a165037314818e6d6b93dc165841e5582063a74`；origin：`https://github.com/microsoft/qlib.git`。
- TradingAgents：`1441337941cfca71085719daa1997cb3a4335694`；origin：`https://github.com/TauricResearch/TradingAgents.git`。
- TradingAgents-CN：`7f7afac61695d599edb7b579af004c236d940aa2`；origin：`https://github.com/hsliuping/TradingAgents-CN.git`。

已有 GitNexus 索引：OpenBB、Qlib、TradingAgents、TradingAgents-CN；list_repos 返回的 lastCommit 与上述 HEAD 相同。后续用 Qlib context 核实 task_train 调用关系，主要证据仍为直接源码阅读。其余两仓库未在返回的索引清单中，本次不创建索引。

## 已确认源码事实

### R-001：TradingAgents 当前本地基线为 TypeScript 项目

证据：`references/TradingAgents/package.json`：`name=tradingagents`、`version=1.0.2`、`type=module`、`engines.node=>=22`；build 使用 `tsc -p tsconfig.build.json`，CLI 指向 `dist/cli/main.js`。其依赖包括 AI SDK 及 yahoo-finance2。

影响：不能直接套用旧版 Python/LangGraph 集成假设。阶段 1 已补齐源码入口与调用链，见 R-004；推荐候选为独立 Node Worker，具体程序接口/JSONL 的部署代价和可运行性留 M0 验证。此处未冻结最终集成方案。

### R-002：TradingAgents-CN 为混合授权，且引擎跨入专有目录

证据：`references/TradingAgents-CN/LICENSE:5-20` 明确分层：`tradingagents/`、`cli/`、`docs/`、`tests/`、`web/` 及根配置列为 Apache-2.0；`app/`、`frontend/`、`core/` 列为专有组件，声明允许个人使用与评估、教育用途，限制再分发和商业使用（需商业许可）。这里只记录原文范围，不推导整个项目的最终授权结论。

关键依赖证据：`references/TradingAgents-CN/tradingagents/graph/trading_graph.py:40-41` 分别导入 `app.utils.api_key_utils.truncate_api_key` 和 `app.core.jdyun.get_llm_max_retries/is_jdyun_mode`。

影响：即便选择声明开放的 tradingagents 目录，也不能据此假定现有引擎可以脱离 app 独立复用。尚未证明这是全部跨目录依赖；需要在授权边界确认后继续追踪。禁止以 Worker/API 隔离视为许可证问题已经解决。见 D-001。

### R-003：CN 依赖栈不能直接替代平台建议栈

证据：`references/TradingAgents-CN/pyproject.toml` 声明 Python >=3.10，项目版本 3.0.0，依赖包含 FastAPI、MongoDB 客户端 motor/pymongo、APScheduler、LangGraph、LangChain 以及 `openai>=1.0.0,<2.0.0`。

影响：不能将其整包直接安装视为 PostgreSQL/Celery 架构已经集成；也不能假设它与 TypeScript TradingAgents 是相同执行引擎。具体冲突需结合隔离环境方案验证，本阶段不安装验证。

## 根许可证初查

已直接读取六个本地根 LICENSE：TradingAgents 为 Apache-2.0；Qlib、AKShare、daily_stock_analysis 为 MIT；OpenBB 根声明 Apache-2.0；CN 见 R-002。

这些仅是根文件观察，不能替代子目录、第三方组件、NOTICE、分发包和依赖授权核查。后续实际复用前按目标模块列明保留声明与归属材料。数据供应商条款不由代码许可证覆盖，本次没有验证数据授权。

## 阶段 1：核心引擎定向研究

以下为已阅读源码支持的静态结论，不代表运行验证通过。版本均绑定上面的 Commit。

### R-004：TradingAgents 当前是会话式可委派引擎

路径前缀：`references/TradingAgents/`。

- `src/engine/factory.ts:createEngine` 根据显式 settings 创建模型 client、工具和 Engine；settings 支持 providers、catalog、limits、evidence、restore。它提供源码层程序入口，但 package.json 的 private=true，不能假设已提供可直接安装的稳定公共 SDK。
- `src/engine/engine.ts:Engine.ask` 返回 Turn（id、AsyncIterable events、outcome、cancel）。其内部构建 TurnRuntime 并调用 runAgent；EngineOptions 可注入主 Agent、子 Agent、skills、工具 registry、memory、limits。
- `src/headless/run.ts:runHeadless` 调用 ask 并遍历事件，支持 jsonl/answer，传递 AbortSignal；退出码区分 completed/failed/capped/cancelled。输出管道失败会 cancel，说明适合封装非交互式适配层，但不是现成 HTTP 服务。
- `src/engine/session.ts` 使用会话追加文件和 turn commit 恢复状态；未完成 turn 不直接作为已完成对话恢复。`src/engine/engine.ts:state` 在忙碌时拒绝取状态。
- `src/tools/evidence-store.ts:EvidenceStore/citationsOf` 管理证据和引用；平台仍须验证引用能否定位实际数据及其历史时点。

输入：问题、模型/限额/工具/会话配置。输出：事件流、TurnOutcome（状态、answer、usage、runs、evidence、history、durationMs）。设计候选：独立 Node Worker 适配程序入口或 JSONL，不直接在 FastAPI 进程中执行 Node 引擎。A 股 Provider、平台任务状态与证据存储映射需要封装；不预设当前内置数据路由完整支持 A 股。

### R-005：CN 主研究目标应为 WorkflowEngine，旧 Graph 不能作为新集成入口

路径前缀：`references/TradingAgents-CN/`。

- `tradingagents/graph/setup.py:GraphSetup` 文件与类均明确标注 legacy 废弃，并指向 core/workflow/builder.py；`app/services/simple_analysis_service.py:SimpleAnalysisService._get_trading_graph` 在原代码前直接 raise RuntimeError，不能因为旧实现仍存在就认为它仍可执行。
- `app/services/unified_analysis_service.py:UnifiedAnalysisService.analyze` 接收 stock_code、analysis_date、workflow_id、parameters、progress_callback、task_id、user_id；先 load_workflow，构建 legacy_config，创建 WorkflowEngine，load，构建工作流 inputs，调用 execute_async，再 _format_result。异常返回 success=false、task_id、stock_code、error。默认分析日期取当前日期，因此平台必须显式传入 as_of，不能依赖默认日期。
- `core/workflow/engine.py:WorkflowEngine.load/validate/compile/execute_async`：校验定义，经 StateRegistry 生成动态状态，再由 builder.build 构图；异步执行以 compiled_graph.astream(stream_mode=updates) 收集节点更新。工作流定义、状态 schema、执行状态与平台任务必须分别版本化。
- `core/workflow/builder.py` 导入 LangGraph StateGraph、START、END、ToolNode，并直接依赖 app 工具。`core/workflow/templates/v2_stock_analysis_workflow.py` 定义 parallel_analysts→六类分析节点→merge_analysts→debate 等连接；这是模板结构证据，不是并行正确性或质量保证。
- `app/worker/analysis_worker.py:AnalysisWorker` 有 v2/unified/legacy 分支；unified 分支取 get_unified_analysis_service 并调用 execute_analysis_for_ab_test，存在遗留分支，不能将 analyze 路径称为全仓唯一入口。
- `app/routers/analysis.py` 有单股/批量、任务状态/结果/取消接口，引用当前用户认证。复用业务语义，不直接搬其整套路由与数据库。
- `frontend/src/router/index.ts` 使用 Vue Router、Element Plus、auth/app store 和 pro.routes；与 QuantAI 的 React/Ant Design 建议栈不同。保留页面交互与业务研究，直接复用组件需要额外兼容方案与授权核实，不能当 React 组件导入。

直接复用候选：经授权及验证的 WorkflowEngine/工作流定义/Agent 能力。需适配：用户上下文、证券标识、数据输入、进度、模型限额、报告结构、MongoDB/Redis 耦合。平台自己负责统一任务契约、数据版本与账户权限；不再实现一套通用 Agent 图执行器。app/frontend/core 均保留研究及候选资格，授权状态见 D-001。

### R-006：Qlib 研究闭环与数据准备

路径前缀：`references/qlib/`。

1. `scripts/dump_bin.py:DumpDataBase` 读源 DataFrame，save_calendars/save_instruments，按日历对齐后 _data_to_bin；这是 Qlib 数据格式转换能力。Parquet 并不自动等于 Qlib provider 数据，平台需提供快照→转换清单→Qlib 数据目录适配，优先调用已有 dump 工具而非重写其二进制格式。
2. `qlib/data/dataset/handler.py:DataHandlerLP.setup_data` 与 `qlib/data/dataset/__init__.py:DatasetH.prepare` 是预处理和分段取数入口。`examples/benchmarks/LightGBM/workflow_config_lightgbm_Alpha158.yaml` 配置 Alpha158、LGBModel、fit 起止与 train/valid/test。示例日期只证明支持配置，不能证明任意调用无泄漏。
3. `qlib/model/trainer.py:task_train/_exe_task`：建立 recorder；实例化 model/dataset→model.fit→保存 params.pkl 与 dataset→按 record 配置 generate。记录 task_config、主机标签和参数，平台仍需补数据 hash、代码版本、随机种子、依赖环境指纹。
4. `qlib/workflow/record_temp.py:SignalRecord.generate` 调用 model.predict，保存 pred.pkl，DatasetH 情况另取 label.pkl；SigAnaRecord 对信号做分析，PortAnaRecord 为组合分析记录模板。预测分数是模型输出，不是天然校准的收益概率。
5. `qlib/backtest/__init__.py:backtest`：get_strategy_executor→backtest_loop，输入时间、strategy、executor、benchmark、account、exchange_kwargs，输出组合/交易指标。示例使用 TopkDropoutStrategy，适合作为首个验证策略候选。
6. `qlib/backtest/exchange.py:Exchange` 提供 deal_price、limit_threshold、volume_threshold、trade_unit 和费用配置；注释说明 close 缺失视为停牌、factor 缺失会影响交易单位取整。不能用示例统一阈值 0.095 代表所有板块、ST 与历史规则。T+1、公司行动、当日可卖持仓和不同市场约束须单独验证，未被本次阅读证明自动完整满足。

直接复用候选：Qlib handler、dataset、模型、策略、回测执行和 recorder。需适配：数据源/PIT/格式转换、规则配置、结果入库及任务进度。避免重复实现研究模型和回测循环；只有证明约束缺失时才设计插件扩展。

## 阶段 2：数据层定向研究

### R-007：AKShare 目标能力及限制

路径前缀：`references/akshare/`。

- `akshare/stock/quote/stock_hist_em.py:stock_zh_a_hist_em` 输入 symbol、period、start_date、end_date、adjust，映射 qfq/hfq/原始至上游 fqt，调用东方财富历史行情端点并输出中文列 DataFrame，缺数据可返回空表。该基线函数名带 `_em`，不要直接采用旧资料中的名称与路径。
- 同函数使用以代码首位判断市场的映射，不能仅凭文档“沪深京”宣称所有证券已正确覆盖；北交所及特殊代码须在适配验证中单列。
- `akshare/stock/finance/stock_yjbb_em.py:stock_yjbb_em` 按报告期分页拉取，字段含“最新公告日期”。它没有在此入口要求 as_of，也没有证明保留每次修订历史；不能直接声称支持财报完整 PIT。
- `akshare/calendar/calendar_trade_date_hist.py:calendar_trade_date_hist_sina` 获取和解码历史日历并补历史缺日。其能力不等于未来休市安排或跨市场统一日历。

适配原则：显式参数（不使用函数默认报告期）、字段/单位字典、数值缺失标记、来源与抓取时间、原始响应或合规留存摘要、模式漂移检测。手/股等成交量单位必须按来源核实后转换，不能靠列名推断。数据取不到时保留缺口，不补造数据。

### R-008：OpenBB Provider 模式

路径前缀：`references/OpenBB/openbb_platform/core/openbb_core/`。

- `provider/abstract/provider.py:Provider` 持有 fetcher_dict、credentials、instructions；模型能力与凭据属于供应商，不应把凭据分发到浏览器。
- `provider/abstract/fetcher.py:Fetcher.fetch_data`：transform_query→extract_data（支持异步）→transform_data；流式子类改走 stream_data。`query_params.py:QueryParams` 基于 Pydantic，支撑参数校验。
- `provider/registry.py:RegistryLoader.from_extensions` 从 ExtensionLoader provider_objects 加载，缓存 registry；加载失败有警告/调试分支。平台应在启用 Provider 时显式校验能力，不能静默当作已可用。

采用其参数—提取—标准化与注册模式；优先最小 core/目标 Provider SDK 候选，避免安装 openbb 聚合包带入全部图表、CLI 和数据供应商。是否直接依赖 openbb-core 或仅按平台接口封装目标 SDK，留待最小实验决定，暂不替换任务书栈。

### 数据可行性清单（源码能力不等于可用授权）

- 主数据与当前行情：AKShare 候选，需核实交易所、上市/退市覆盖、更新时点与分发权限；当前快照不能替代历史股票池。
- 历史日线：R-007 提供入口，需核实覆盖、复权基准/修订、停牌与单位。计划按收盘后调度，更新时间是待验证目标，不承诺供应商 SLA。
- 财务：报告期字段与最新公告日期可取；修订历史和可得时间存在缺口，缺少证明时禁止作为严格 PIT 回测输入。
- 日历：历史接口存在；未来日历、临时休市及港美股另需权威/获授权来源。
- 公司行动/复权因子、逐日 ST/板块规则、历史成分、退市样本：本次未确认完整来源，列为严格回测前置缺口。
- 资讯舆情：参考 CN/daily 的查询与聚合机制；正文留存、再分发、历史发布时间及更新记录需来源逐项核实。历史回测禁用当前搜索补历史证据。
- 港美股：只设计 market/currency/calendar/provider 能力边界，本轮不承诺数据覆盖。

## 阶段 3：平台业务参考链路

### R-009：daily_stock_analysis 的分析、任务与通知

路径前缀：`references/daily_stock_analysis/`；已读取其 AGENTS.md，本次不修改该仓库。

- `src/core/pipeline.py:StockAnalysisPipeline.run` 接收 stock_codes、dry_run、send_notification、merge_notification、current_time、analysis_targets；管理列表、并发处理和结果收集。`fetch_and_save_stock_data` 根据冻结的目标日期判断缓存并获取闭合日线，返回成功与错误信息。`analyze_stock` 处理趋势、资讯上下文及 analyzer.analyze，另外存在 Agent 分支，不能说所有分析只有一种实现。
- 同文件 `_save_local_report/_send_notifications` 将报告持久化和发送分开；news_result_count 与 evidence_present 的处理区分“有模板文字”和“有新闻证据”。这适合平台的证据缺失状态设计。
- `src/services/runtime_scheduler.py:RuntimeSchedulerService` 有 start/stop/reconcile_from_config/run_now/status，另有 watchdog 和子进程超时处理。复用候选为调度业务规则/适配，平台统一 Celery 任务不能再原样启动第二套独立调度器。
- `src/notification.py:NotificationService.send_with_results` 与 NotificationDispatchResult/ChannelAttemptResult 表明可记录分渠道结果；通知失败应与研究失败分离。首期平台仅站内通知，外部渠道默认关闭，发送需用户配置与授权。

## 版本兼容与依赖隔离结论

- AKShare pyproject.toml 要求 Python >=3.11.5、pandas>=2.2.2；OpenBB 平台 pyproject.toml 要求 >=3.11.5,<4；CN 要求 >=3.10 且 openai<2；Qlib pyproject.toml 要求 >=3.8、mlflow<3.13、filelock 指定范围，包含 Cython/NumPy 构建依赖。
- 建议后续 Python 环境以 3.11 的合适补丁版作为验证候选，不将“最低版本有交集”等同完整兼容。CN、Qlib、数据 Worker 分环境锁依赖；Node Worker 单独锁包。
- 未进行依赖解析、wheel/Windows/Linux 安装、调用或性能验证；不指定未经验证的完整锁文件。数据 SDK/模型 SDK/执行引擎不共享不可控的大型依赖环境。
- 根 LICENSE 之外仍需复用模块的 NOTICE/第三方依赖归属清单，CN 新主路径位于专有 core，不能只核查 legacy 开放目录。

## 方法与验证限制

GitNexus context 支持 task_train→_exe_task/记录器的调用关系；关键实现另直接阅读。query 因 FTS 扩展不可加载而降级，没有安装或修复索引，转用 rg 与直接读源码。未进行全仓覆盖、安全审计或收益评估。

## 实施阶段仍需验证

- 各候选引擎的最小集成、取消/恢复与证据结构校验。
- Qlib 实际数据转换、交易约束插件及确定性回归。
- 依赖可安装性、Worker 成本、模块授权材料与供应商数据授权。

上述属于实施验证门槛，不得作为本次静态研究已通过项引用。
