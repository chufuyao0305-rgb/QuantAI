# AI 与量化引擎集成

## M0 量化实验实测状态（2026-12-13）

模型预测闭环已用实际 `DatasetH`、`DataHandlerLP`、`LGBModel` 和 `TopkDropoutStrategy` 跑通。预处理仅拟合训练段，验证用于早停，测试预测用独立的纯特征数据集。前一会话收盘可得的 Parquet 分数驱动次会话开盘的演示成交。两次独立训练与回放均通过，结果、散列和限制见 D-014 与 PROGRESS。

真实智兔日线样本已复用同一 dump 工具完成转换，pyqlib 0.9.7 实际回读 8 行 11 字段。两套价格以前缀区分，只导出数据研究字段。样本的观测日期、历史可得时间和供应商复权锚点分别看待。外部公司行动、撮合规则与实盘数据回测留后续验证。见 D-012。

`experiments/m0/verify_qlib_pipeline.py` 只读运行参考 dump_bin.py，再调用已安装 pyqlib 0.9.7 的 D/TopkDropoutStrategy/SimulatorExecutor/backtest；不是参考 HEAD 全仓集成。合成 OHLCV → Parquet/版本化 manifest → Qlib 原生数据 → 回测/订单/持仓 → 独立现金权益核对与复现已跑通。复用成熟引擎，未另写撮合或回测循环。

原生数据为 float32，逐字段按该表示精确比较；计算重跑容差 1e-8。信号仅用当前及过去收盘价，在下一会话开盘价执行，未接先前非金融合成模型。strict 直接拒绝，限制及版本 hash 跟随结果。完整真实市场规则、AI 事件/取消/预算契约仍未验证，M0 整体未通过，正式 Adapter 以下文设计为准。实际数据与测试统计见 PROGRESS/D-011。

## 共用运行契约

平台自有 EngineAdapter 契约是隔离边界，既不复制开源引擎执行器，也不把其内部对象泄漏给页面。请求 EngineRequest：schema_version、run_id/task_id/attempt/fencing_token、engine/version、operation、workspace/user_context、as_of、dataset/manifest refs、parameters、limits、secret_refs、trace_id。Worker 仅取得获授权的短期凭据，返回数据不包含密钥。

EngineEvent：run_id/attempt、engine_seq、step_key、type、occurred_at、payload。适配层校验并映射为平台 task seq，保留原 seq 便于诊断。Event 类型含 step.started/progress/completed、usage、artifact.produced、warning、error。引擎发完成事件不直接改数据库终态，必须等待结果校验与事务提交。

EngineResult：status、output_schema_version、artifact manifests、metrics/claims/evidence refs、usage、restrictions、error(code/retryable)。status 映射见 05；capped 不能直接映射 succeeded，只有产物满足对应业务 schema 才能成为受限有效报告，否则 failed。取消/超时与校验失败单独记录。

能力注册 EngineCapabilities：operations、输入字段/频率/市场、流式/取消/恢复、可接收数据快照、输出 schema、资源需求。不能因为 engine 可启动就宣称支持任意 A 股历史研究。

## TradingAgents Adapter（候选）

已在 M0 实际运行固定版本的 `createEngine`、`Engine.ask` 和进程内 `runHeadless`。模型传输使用离线固定响应。引擎实际产生连续 `seq`、流式输出、真实算术工具事件、用量及终态，验证了 AbortSignal、重复取消和输出故障。上游 `turn.completed` 可对应 `completed` 或 `capped`，按最终结果映射。JSONL 映射码分别为 0 成功、3 触顶、130 取消、1 失败或输出故障。输出失败时内部引擎可已取消。详细证据见 PROGRESS 与 D-013。

依据 01 R-004，使用固定源码版本构建 Node >=22 隔离环境，候选入口 createEngine+Engine.ask，备用为 runHeadless JSONL 封装。不是在 Python 内 import TypeScript，也不把 Node 当 Celery Worker。

平台 Python bridge 取得任务后把 EngineRequest 交内部 Node 服务/子进程；Node 输出事件及 outcome，经 bridge 映射后交统一结果校验。内部服务协议需认证、请求大小/并发/超时上限；JSONL 方案要区分 stdout 协议与 stderr 日志、处理背压/破管和进程树退出。选择须通过最小实验，当前不冻结。

注入平台 Provider/tool registry，数据工具读取冻结证据包或获准快照，历史模式关闭任意当前网络数据。模型端点、limits、catalog、工具和证据 store 通过 settings 注入。平台预算是总控制，内部 step/token 限制为第二层。内置 compute/其他工具需逐项核实执行能力与权限后才启用。

ask cancel/AbortSignal 接平台取消；会话与历史按 run 隔离，跨用户不共享 memory。session 恢复只接受可信归属和完整 commit；跨 run 使用记忆需明确启用且按历史可得时间过滤，默认历史回测不加入未来记忆。

待验证：稳定公共 SDK 发布、A 股 Provider、结构化报告映射、总预算执行、真实子进程控制、崩溃恢复。事件和取消证据限于上述 M0 实测范围。

## TradingAgents-CN Adapter（有条件候选）

M0 已按用户确认的本机个人评估范围运行实际 WorkflowEngine 和 LangGraph 控制图。依赖、无网报告与流式事件已验证到最小路径。进度回调抛普通取消异常时，上游吞掉异常并继续完成。外层 `asyncio.Task.cancel()` 会停止本次异步等待节点且不给成功产物，但 `last_execution.state` 停在 `running`。适配器需独立记录取消终态，并用任务当前 attempt/fencing 校验迟到结果。同步线程、数据库、生产图和服务层状态尚待验证。见 D-015。

保留 app/frontend/core 全目录研究。新适配路径以 UnifiedAnalysisService/WorkflowEngine 为目标，不能新接已 raise 的旧 TradingAgentsGraph。输入映射：instrument_id→经核实的 provider stock_code，as_of→显式 analysis_date 与证据过滤；日期字段精度不足时适配层保留原 as_of 并执行证据时点约束。

工作流 definition/version→load→validate/compile→execute_async；节点事件与最终 _format_result 转平台契约。工作流 state 的可合并字段、并行结果冲突、历史记忆与工具能力必须在最小实验验证，不能仅凭模板有 fan-out 边认定安全并发。

MongoDB、Redis progress、app 配置、user/memory 等是已识别耦合，比较方案：经授权将其作为完整隔离服务，或经授权封装最小引擎依赖；不在未核实依赖时搬单个目录。frontend 是 Vue，直接 UI 复用需另行选型；当前研究其交互并按建议 React 栈设计平台。

核心新主路径位于专有目录，实际使用/打包前核实用途和许可。独立进程/API 不是授权豁免；具体检查不阻塞只读研究。没有获得许可材料时，文档可保留方案但不能标记“可商业发布”。

## Qlib Adapter

1. Dataset export：平台 published manifest→字段/单位/证券映射→Qlib dump 工具→calendars/instruments/features→产物 hash。转换目录只读且按 dataset_version 唯一；进程独立 qlib.init，避免多个 provider_uri 污染全局配置。
2. Factor/train：从白名单模板生成 Alpha/handler/model 配置，训练段拟合处理器，显式 split、label、purge/embargo、seed、resource_limit；调用 task_train，捕获 recorder_id/配置/模型/数据集 artifacts。
3. Predict：使用受信模型+对应特征 schema，取预测与 label 的不同可得时间；predictions 只保存预测时能计算的特征，标签仅用于事后评价。
4. Backtest：策略/执行器模板→exchange rules adapter→backtest→净值、订单、持仓、指标和拒单；确定性指标层固定口径。交易规则缺失则 strict 不执行，不靠示例阈值补齐。
5. 结果：记录 Qlib recorder_id 与平台 run_id 映射，导出平台规范 artifact；不得直接暴露 MLflow/pickle 给不可信客户端。读取已有模型需信任来源/hash，拒绝用户上传可执行 pickle。

边界：Qlib 提供成熟模型/数据处理/回测能力；平台补统一源数据、历史时点、任务预算、权限、金融规则配置与审计。交易规则扩展仅在验证 Qlib 原生能力不足时做插件，不另造同功能回测循环。

## 数据与每日分析适配

AKShare 在 data Worker 中运行，显式 endpoint/参数与字段映射；取数、单位标准化、质量、发布分步骤。请求失败返回结构化错误，不空表当成功。OpenBB 的 provider/fetcher 模式用于统一参数—提取—标准化；实际启用哪一 SDK 以最小依赖/授权验证决定。

daily_stock_analysis 可复用分析/报告/通知能力和按冻结日期续跑的规则；若委托其 pipeline，关闭其独立 schedule/外部通知，由平台统一调度与权限。不能同时开两套调度导致重复付费或投递。模型调用、报告与状态仍映射平台契约，避免把一串 Markdown 当完整机器结果。

## 版本、错误与实施实验

固定引擎 Commit、适配器版本、schema 版本与镜像/锁文件 hash；上游升级先过契约和金融约束离线样例，再允许发布新的 engine version，不改旧 run。

最小实验顺序：无网络 fixture 引擎→事件/取消/重复投递→Qlib 小型离线数据转换与训练/预测/回测→CN 授权范围内的 stub 模型/数据工作流→获准后小额真实供应商连通性。当前不执行这些实验。通过条件见 12，不以演示报告或收益高低代替接口/数据正确性。
