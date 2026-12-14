# API 设计契约

## M1 个人自选接口（2026-12-13）

沿用当前样本的 snapshots.manage 权限，按会话工作区和账号隔离。写入均验证 Origin 和会话 CSRF。权限不足返回 403，不可见的分组或证券返回 404。组名和备注按纯文本处理，审计不记录其内容。

- GET /api/v1/watchlists 返回 workspace_id 与个人分组 items。每组有 id、name 和成员 items。每个成员含 instrument_id、local_symbol、market、note、etag、quote。quote 复用最近日线的原价字段、日期、来源、币种和快照 ID。无有效报价时为 null，已失去来源授权的证券不返回。
- POST /api/v1/watchlists 接收 name（去除两端空白后非空，原输入最多 64 字符）和可选 workspace_id 校验，创建成功 201，同名 409 GROUP_EXISTS。
- PUT /api/v1/watchlists/{id}/items/{instrument_id} 接收 note（最多 500 字符，默认空）。首次加入无需版本，成功返回 200 和 ETag。相同内容重发不重复插入。修改现有备注或 DELETE 同路径移除现有成员须携带 If-Match，值为带双引号的成员 etag。版本冲突返回 409 VERSION_CONFLICT，移除成功或已不存在返回 204。

## M1 历史日线（2026-12-13）

GET /api/v1/instruments/{instrument_id}/bars 支持 snapshot_id、start、end、frequency=1d、price_basis=raw 或 br。日期范围含两端，默认完整快照、不复权。未传 snapshot_id 时取唯一可见当前版本，多个候选返回 409 SNAPSHOT_REQUIRED。倒序日期、不支持的频率、价格口径或单独指定 adjustment_version_id 返回 422。沿用快照权限，未授权角色 403，不可见或不匹配的证券和快照 404，完整性失败 409 ARTIFACT_INVALID。

响应含证券及供应商代码、来源、快照 UUID 和版本、日历版本、文件与原响应摘要、采集时间、入库时间、覆盖区间、币种、成交量单位与限制。items 按日期升序，字段为 trade_date、open、high、low、close、previous_close、volume_shares、turnover_amount。区间无记录返回空数组，不填补缺口。仅供本机样本查看。

## M1 证券与日历查询（2026-12-13）

沿用 snapshots.manage 权限及智兔工作区绑定。无权限返回 403，未知、跨工作区或已撤销绑定的详情返回 404。快照列表和详情新增 instrument_id、alias_id、calendar_version_id。旧快照缺少关联时三者为空。

- GET /api/v1/instruments 支持 query 模糊查本地代码或供应商代码，market 精确过滤交易所，asset_type 当前支持 stock，include_delisted 默认 false，trade_date 可过滤当日有效映射。当前最多查询 50 条映射，按证券 UUID 归组。GET /api/v1/instruments/{id} 返回证券身份、状态及可见映射的别名 ID、供应商、代码和覆盖区间。
- GET /api/v1/calendars/{version_id} 返回 market、timezone、source、hash、sessions。start_date 与 end_date 含两端，倒序返回 422。可独立传带时区的 as_of，instant 返回市场当地 trade_date、kind 与 in_session。无时区返回 422。已知休市为 false，缺失日期或仅有行情观测为 null。区间左闭右开。

## M1 本地日线样本接口（2026-12-13）

需要当前工作区管理员的 snapshots.manage 权限。智兔还需 API 进程绑定对应工作区。继承会话、Origin、CSRF 与统一响应约定。

- POST /api/v1/data-syncs 接收 workspace_id、source_id（fixture 或 zhitu）和 UUID 请求头 Idempotency-Key。仅导入白名单固定输入。新建返回 202，重发返回 200，同键不同来源返回 409。通过任务接口查看状态、取消或订阅事件，成功结果含 snapshot_id、version、rows。
- GET /api/v1/snapshots 返回 workspace_id、zhitu 可用标记和最新 50 个版本。GET /api/v1/snapshots/{id} 返回来源、首次提交任务、版本、清单、产物 ID 与当前标记。校验异常时列表显示 manifest=null、current=false，详情返回 409 ARTIFACT_INVALID。
- GET /api/v1/artifacts/{id}/download 校验后返回 Parquet 二进制附件。无权限 403，跨工作区或未绑定来源 404，文件缺失或不一致 409。客户端不能指定文件路径。

## M1 任务接口（2026-12-13）

当前支持登录统计，沿用下节的会话、Origin 和 CSRF。所有接口均需 audit.summary，当前仅管理员可用，列表及详情同时限制当前工作区和提交人。

- POST /api/v1/tasks/login-summary 需要 UUID 格式 Idempotency-Key，JSON 为 workspace_id 和 days（1、7 或 30）。按任务创建前连续 N×24 小时的 login 审计事件汇总次数及不同账号数。工作区不匹配返回 404。首次 202，同键同参数返回 200 和当前状态，参数不同返回 409 IDEMPOTENCY_CONFLICT。
- GET /api/v1/tasks 返回 workspace_id 和最新 20 条 items。GET /api/v1/tasks/{id} 附带按 seq 排序的 events，越界 404。无权限返回 403。任务含 task_id、run_id、input_hash、links.task、created_at、days、attempt、status、error_code、result、sha256、can_cancel、last_event_id、batch_id 和 batch_counts。成功时 result 含 logins 和 accounts。查询失败为 SUMMARY_FAILED，第三次租约耗尽为 LEASE_EXHAUSTED。
- POST /api/v1/tasks/login-summary-batch 使用 workspace_id 和 UUID 格式 Idempotency-Key，一次提交 1、7、30 天三项，共用统计截止时间。首次 202，重发 200，返回 batch_id、items。各项的 batch_counts 含 total、succeeded、failed、cancelled。
- POST /api/v1/tasks/{id}/cancel 接收 reason（user_request 或 duplicate）。queued 转 cancelled 返回 200，running 转 cancel_requested 返回 202，重复请求等待期间返回 202。终态返回 409 TASK_TERMINAL。取消只作用于指定子任务。
- GET /api/v1/tasks/{id}/events 返回 text/event-stream。首次可携带 ?after=快照的 last_event_id，断线重连优先用 Last-Event-ID。默认从 0 开始，仅发送游标之后的事件。id 为 seq，data 含 schema_version、task_id、seq、attempt、type、payload 和 occurred_at。注释心跳不占序号，终态后关闭。游标越界或所需事件缺失返回 409 EVENT_HISTORY_EXPIRED 和 error.details.snapshot，负数及非法游标返回 422。流内权限失效或事件缺失发 reset 并关闭，客户端重新读取授权快照。

## M1 已运行接口（2026-12-13）

同源 /api/v1。GET /auth/csrf 返回 data.csrf 并设置安全 Cookie。所有 POST 校验 Origin 与 X-CSRF-Token，已登录操作再比对会话摘要。POST /auth/login 接收 login、password，GET /auth/me 恢复会话，POST /auth/workspace 接收 workspace_id，三者返回 user、workspaces、workspace_id、permissions。POST /auth/logout 撤销会话并清 Cookie。GET /members 仅允许当前工作区拥有 members.read 的管理员，返回 workspace_id、items，首版按 login 排序最多 50 人。其余接口仍属设计。

登录每分钟每账号 5 次、每直连地址 40 次，超限 429。无效登录和失效会话 401，CSRF 或权限不足 403，非成员工作区 404，输入错误 422。页面入口和环境配置见 [运行说明](../backend/README.md)。

## M0 本地实验契约（2026-12-13）

CN 个人评估运行 `python -I -B experiments/m0/verify_cn_workflow.py`。本地报告分别记录 `cancel_enforced`、外层任务观察结果、上游状态和是否有输出。`status=observations_verified` 表示复现了报告中的现象，`native_cancel_contract_ready=false` 表示原生终态仍有缺口。未来平台 API 不应将上游进度回调异常当作已取消的确认。见 D-015。

模型闭环通过 `verify_qlib_model_backtest.py --mode exploratory` 本地执行。成功报告返回模型参数、快照与特征版本、分段与剔除行数、回测结果引用、运行记录及限制。重叠分段、特征覆盖不足、预测版本或可得时间错配分别阻断相应阶段。`--mode strict` 在读取快照前拒绝。HTTP 服务仍按下文设计。

AI 实验通过 CLI `node experiments/m0/verify_tradingagents.mjs` 执行。产物含原始事件及验证结果。适配层接收 `v/seq/ts/session/turn/event`，`seq` 是引擎会话内游标。终态以最终 `TurnOutcome.status` 为准。JSONL 备选需要联合退出码、事件和传输错误判断。`turn.completed` 可以对应 `capped`，输出故障可能对应引擎已取消。正式任务 API 与 SSE 持久重放仍按下述契约设计。见 D-013。

真实历史实验分两条 CLI。`zhitu_history_capture.py` 固定日线证券和日期窗口，最多两个 GET，成功返回 `capture_id`、范围、抓取时间和响应散列。`verify_zhitu_history.py <capture_id>` 离线校验原始响应、字段和样本单位，验证实际 Qlib 回读后返回快照版本、行数和 `strict_backtest_ready=false`。缺失或坏数据、范围错配、哈希不一致会导致非零退出。数据路径为本地实验路径。见 D-012。

本轮没有新增 HTTP API 或正式服务。`verify_qlib_pipeline.py` 的 CLI 默认为 `--mode exploratory`；strict 在引擎读取前以 STRICT_UNAVAILABLE 拒绝。成功退出码 0，输出 status/mode/data_kind/snapshot_version/checks/restrictions 及 hash；失败非零，不写成功 verification。快照与产物路径为本地实验实现，不可直接返回浏览器。

本实验错误包括 SCHEMA_INVALID、DUPLICATE_BAR、VOLUME_UNIT_UNKNOWN、NON_FINITE、OHLC_INVALID、CALENDAR_COVERAGE_INVALID、SNAPSHOT_INTEGRITY_FAILED、SNAPSHOT_IDENTITY_FAILED、QLIB_DUMP_FAILED/INCOMPLETE；数据不足不能变空成功。模式/限制保留于导出 verification。下述正式接口尚未实现，M1 再按服务 schema 映射错误。

## 公共协议

基路径 `/api/v1`，JSON UTF-8。已运行接口见首节。ID 为 UUID；证券显示码与外部 provider_symbol 不代替 instrument_id。认证/CSRF 见 06；所有资源按当前会话的 workspace membership 鉴权，workspace 切换必须由服务端核实。

响应：成功 `{data,meta:{request_id,schema_version,next_cursor?}}`；错误 `{error:{code,message_key,params,details,retryable},meta:{request_id}}`。稳定 code 用于本地化，details 不泄露堆栈/密钥。列表 `{data:{items:[...]},meta:{next_cursor,...}}`，默认 limit=50、上限200，排序白名单，使用稳定游标。金额/精确数量用字符串+currency/unit；缺失值 null+missing_reason，不返回 NaN。

时间戳 RFC3339 UTC，展示本地化由前端负责；交易区间 start_date/end_date 均含端点并按 calendar 检查，时间段 start_at/end_at 统一左闭右开。as_of 为明确瞬时，不接受模糊的“历史当天”。参数含单位与 price_basis；GET 缺省使用服务端冻结的当前查询时点并在 meta 返回，不冒充历史查询。

状态码：200 查询/修改、201 创建元数据、202 已受理任务、204 移除未被引用的成员等；400 格式错误、401 未登录、403 功能权限不足、404 不存在或无权资源、409 幂等冲突/状态或版本冲突、422 业务校验失败、429 限流、503 队列/依赖暂不可用。预算不足、PIT 缺口等以 422+稳定错误码返回，不能混作 500。

运行类 POST 必须 `Idempotency-Key`；同作用域键+相同规范化请求返回已有 task，相同键不同内容 409。元数据更新携带 If-Match/版本号防覆盖。审计记录 actor、资源、request_id 与脱敏变更。

## 核心提交与结果 schema

所有运行受理响应 data：`{run_id,task_id,status:"queued",input_hash,links:{task,result?}}`；已存在的幂等请求可返回当前终态。预检 POST 返回 `{valid,errors,warnings,coverage,estimated_cost,max_reservation,precheck_token,expires_at,input_hash}`；token 绑定用户/workspace、规范化配置、数据版本和过期时间，提交时重验，不把预检当作长期授权。

### AI

POST `/analyses/precheck`、POST `/analyses` 请求：instrument_ids（有数量上限）、as_of、dataset_version_id、workflow_version_id、model_config_version_id、language、evidence_scope、mode、budget_limit（amount/currency）、precheck_token（提交必需）。模型配置只传 ID，不传密钥。历史模式禁止联网补当前证据。批次返回 parent_run 与 children 引用。

GET `/analyses/{id}`：id、task_id、status、as_of、inputs_manifest、steps、children、usage、report_id、restrictions、error；成功状态不代表所有外部通知成功。分析列表可按 instrument_id、workflow_id、status、as_of 范围过滤。

### 实验、预测与因子

POST `/experiments`：name、dataset_version_id、factor_version_ids、model_template_id/version、label_spec、split_spec（train/valid/test、purge/embargo）、preprocess_template、seed、resource_limit。仅接受白名单模板参数，服务端校验时间重叠与标签边界。GET 详情返回配置、模型、指标 artifact、任务及限制。

POST `/quant-models/{id}/predictions`：dataset_version_id、start_date/end_date、universe_version_id、output_schema_version；模型、字段、频率和 fit 范围检查后返回 task。GET `/predictions/{id}` 返回 metadata、分页信号查询引用及 artifact；分数不叫收益概率。

POST `/factors/{id}/evaluations`：factor_version_id、dataset_version_id、evaluation_spec、range；结果包含缺失、IC/RankIC/分布/相关性及计算版本，无法计算给 reason。

### 策略与回测

POST `/strategies`：name、template_id、signal_ref、parameters、risk_limits；POST `/strategies/{id}/versions` 增加 immutable 版本，GET 详情返回 version_ids 和 latest 已发布版本，运行必须选具体 ID。

POST `/backtests/precheck`、POST `/backtests`：strategy_version_id、dataset_version_id、universe_version_id、prediction_id?、start_date/end_date、benchmark_id、initial_cash（amount/currency）、calendar_version_id、rule_version_ids、cost_model_version_id、slippage_model_version_id、mode(strict/exploratory)、seed、precheck_token。费用与成交口径为结构化配置，不接受自由自然语言。

GET `/backtests/{id}`：status、manifest、metrics（schema_version、单位、计算口径）、curve_ref、restrictions、tasks、report_id。GET `/backtests/{id}/orders`、GET `/backtests/{id}/positions` 游标分页，订单含 decision_at、execution_at、signal_ref、price_basis、quantity、filled、fees、rejection_code。GET `/backtest-comparisons?ids=...` 限数量，返回 comparability 与差异，不直接合并不同币种/模式。

POST `/backtests/{id}/reproductions` 无需重传最新参数，只可设资源上限；原 manifest 可用且有权限才受理，新 run 记录 reproduced_from。无法复现返回 REPRODUCTION_INPUT_UNAVAILABLE，不切到最新数据。

### 选股

POST `/screens`：name、mode、universe_version_id、conditions、missing_policy、score_formula_version、AI 配置?；POST `/screens/{id}/versions` 创建新版本。POST `/screens/{id}/runs`：screen_version_id、dataset_version_id、as_of、max_candidates、budget_limit?。GET `/screen-runs/{id}` 返回候选、excluded、unevaluated 的分页引用、原始分数与理由、证据/分析 ID；转自选/策略需另行写入，结果不被修改。

## 接口目录与字段归属

以下补齐页面所需接口。除特殊说明，GET 返回 07 对应资源的脱敏视图，POST 元数据返回 id/version/etag，PATCH/PUT 返回新状态/etag；计算型 POST 返回上述 202。创建/版本变更均需 schema 校验和审计；管理员权限与研究者权限见最后一节。

### 身份/系统

- POST `/auth/login`（login/password→安全 session cookie，不返回密码）、POST `/auth/logout`（撤销会话）、GET `/auth/me`（user/workspaces/permissions）、POST `/auth/workspace`（workspace_id→已验证上下文）。
- GET `/members`、POST `/members`、PATCH `/members/{id}`；输入 user/role/status，返回成员脱敏视图；GET `/roles` 返回可分配角色/权限。当前不要求外部邀请邮件。
- GET/PATCH `/preferences`：locale、timezone、theme、default_market，非法时区/语言 422。
- GET `/audit-events`，过滤 actor/action/resource/time；GET `/health/details`，返回服务可达、版本、队列/Worker 指标，外部密钥与内部敏感网络信息不暴露普通成员。
- POST `/backups`、GET `/backups`：一致性清单/状态/时间；POST `/backups/{id}/restore-plans`：target_environment、dry_check→恢复计划与影响；POST `/restore-plans/{id}/executions`：plan_hash、explicit_confirmation→维护任务。只有管理员且维护锁就绪可执行。

### 工作台与证券

- GET `/dashboard`：watchlist_id?、as_of?→行情、研究、任务、质量、预算摘要及各数据截止；GET `/research-activity`→授权研究列表及资源链接。
- GET `/instruments`：query、market、asset_type、include_delisted，返回匹配证券；GET `/instruments/{id}` 返回身份/状态/币种与标识映射；GET `/quotes`：instrument_ids/market、as_of、source?→带时间/来源的快照。
- GET `/instruments/{id}/bars`：start/end、frequency、price_basis、adjustment_version_id、snapshot_id?；GET `/instruments/{id}/fundamentals`：as_of、metrics、report_period、availability_policy；GET `/instruments/{id}/events`：起止/事件类型。响应按 07 字段，均返回 source/snapshot/质量。
- GET `/instruments/{id}/signals`：prediction_id/factor_version_id、range；GET `/instruments/{id}/research-links`：报告、实验、回测和组合的已授权链接。
- GET/POST `/watchlists`（name）；PUT `/watchlists/{id}/items/{instrument_id}`（note）幂等加入；DELETE 同路径移除，不删除证券和旧研究。

### 量化元数据

- GET/POST `/datasets`、GET `/datasets/{id}`、POST `/datasets/{id}/versions`：名称及 snapshot_ids/universe/calendar/fields/range/availability_policy；详情返回 owner 和各版本，运行引用 version_id。
- GET/POST `/factors`、POST `/factors/{id}/versions`：名称/白名单表达式模板/参数/频率；GET `/factor-evaluations/{id}`。GET `/experiments`、GET `/experiments/{id}`、GET `/quant-models`、GET `/predictions/{id}`：过滤数据集/状态/创建时间。
- GET `/strategies`、GET `/strategies/{id}`、GET `/backtests`、GET `/screens`、GET `/screen-runs/{id}`，字段及运行操作如上。列表不能返回完整大表。

### 数据

- GET/POST `/data-sources`、PATCH `/data-sources/{id}`：provider/capabilities/secret_ref/allowed_uses/限流/status，凭据只传引用；POST `/data-sources/{id}/tests`：明确样本范围与开支约束→测试任务，不隐式全量抓取。
- POST `/data-syncs`：source_id、capability、instruments/universe、range、frequency、price_basis、validation_policy；GET `/data-syncs` 返回任务与快照；GET `/data-quality` 按来源/字段/区间/严重度筛选。
- GET `/snapshots`、GET `/snapshots/{id}`：manifest、hash、覆盖、schema、来源和限制；GET `/data-dictionary`：字段、单位、类型、可得时点、映射版本，不返回不可信可执行表达式。

### 模型/工作流/预算

- POST `/secrets`：provider、secret_value→secret_id/masked/status，管理员仅写/轮换；GET/POST `/model-configs`、PATCH `/model-configs/{id}`、POST `/model-configs/{id}/versions`：模型、endpoint_ref、secret_ref、limits/parameters/price_version；PATCH 修改启停等元数据，参数更新创建新版本。
- POST `/model-configs/{id}/tests`：sample_template_id、budget_limit→测试任务；须显式触发，不在保存时自动调用。
- GET/POST `/workflows`、POST `/workflows/{id}/versions`：引擎、图定义、prompt_versions、工具白名单、输入输出 schema；仅注册节点，拒绝任意 class/import/shell。GET 可供研究者选择已发布版本。
- GET `/usage`：按 user/model/task/period 聚合 actual/estimated/pending；GET/PUT `/budgets`：subject/period/currency/limit/concurrency。降低限额低于既有预留时禁止新调用并显示已有责任，不抹掉在途费用。

### 组合/模拟

- GET/POST `/portfolios`、GET `/portfolios/{id}`；PUT `/portfolios/{id}/targets`：as_of、weights、source_refs、If-Match→目标新版本，权重与风险限制校验。
- POST `/portfolios/{id}/rebalance-plans`：target_version_id、paper_account_id?、as_of、data/rule refs；GET `/rebalance-plans/{id}`：差额、现金、订单建议与限制。
- GET/POST `/paper-accounts`：name/currency/initial_cash/rule_version_id；GET `/paper-accounts/{id}` 与 GET `/paper-accounts/{id}/ledger`。只有虚拟金额，无入金 API。
- GET/POST `/paper-orders`：account_id、instrument_id、side、type、qty、limit_price?、tif、client_order_id、rebalance_plan_id?；受理不等于成交，返回 order_id/status。POST `/paper-orders/{id}/cancel` 幂等，只撤未成交量；GET `/paper-fills` 按 account/order/date 分页。

### 资讯/预警/报告

- GET `/news`、GET `/news/{id}`：证券/来源/发布时间/as_of，返回元数据与获授权摘要/链接；GET `/news-topics`：topic/window/model_version→聚合及覆盖。
- GET/POST `/alert-rules`、PATCH `/alert-rules/{id}`：condition/scope/channels/silence/calendar/version；POST `/alert-rules/{id}/tests`：snapshot/as_of、send=false 默认→测试任务。外发需额外 send=true、渠道授权和权限校验。
- GET `/alerts`、PATCH `/alerts/{id}`：只允许 acknowledged/read 等用户状态，不改触发事实。
- GET `/reports`、GET `/reports/{id}`、GET `/reports/{id}/evidence`：内容/引用、来源 run、语言/限制；POST `/reports/{id}/exports`：format（初期 HTML/JSON，PDF 后续验证）、language_existing_version→export task；GET `/artifacts/{id}/download` 再鉴权并受控传输，不返回任意路径。

### 任务/调度/事件

- GET `/tasks`、GET `/tasks/{id}`：含 attempt/steps/links/错误码/取消能力；POST `/tasks/{id}/cancel`：reason→cancel_requested 或已终态冲突；POST `/tasks/{id}/retries`：原输入新 attempt，预算重验；不允许改变输入后还称重试。
- GET `/tasks/{id}/logs`：attempt/cursor，脱敏日志；GET `/tasks/{id}/events`：SSE，Last-Event-ID 恢复，event id 为 task seq；data 含 schema_version/task_id/attempt/type/payload/occurred_at，心跳不是进度。过期游标返回 EVENT_HISTORY_EXPIRED 并给快照重建入口，终态断线可 GET task 确认。
- GET/POST `/schedules`、PATCH `/schedules/{id}`：job_type/config_version/timezone/calendar/trigger/misfire_policy/status，响应 next_fire_at 和最近任务；调度引用版本，禁用不撤销已运行任务。

## 权限与错误语义

管理员：模型、密钥、来源、预算、成员、系统健康详情、备份恢复与调度治理。研究者：自己/工作区授权范围内的研究、版本、组合、模拟、预警；只读：GET 与获准导出，不触发计算。模型/工作流配置详情对研究者只返回可选项与非敏感参数。

稳定错误例：DATA_COVERAGE_INSUFFICIENT、PIT_UNVERIFIED、RULE_VERSION_MISSING、MODEL_DISABLED、BUDGET_EXCEEDED、EVIDENCE_INVALID、ENGINE_TIMEOUT、TASK_TERMINAL、VERSION_CONFLICT、IDEMPOTENCY_CONFLICT、SOURCE_LICENSE_UNCONFIRMED。错误须明确是否可重试；不得把授权失败伪装空成功。

## 演进与验证

契约带 schema_version，兼容字段只追加；语义破坏走新版本。实施时由 FastAPI 生成 OpenAPI，前端生成类型，增加核心请求/结果/事件的契约验证和分页/权限/幂等测试。本文不冒充已经生成或验证的 OpenAPI。

## D-024 同步质量拒绝

既有同步任务查询返回失败终态，新增 EMPTY_BARS、MISSING_BAR_FIELDS、INVALID_BAR_SCHEMA；INVALID_BARS 与 INVALID_VOLUME 覆盖非法类型及非有限值。不回显原始数据，不新增 API。字段级诊断与独立报告查询待实现。

## GET /api/v1/data-quality（D-025）

需登录及 snapshots.manage 权限。返回 data.items，字段 task_id、attempt、outcome、code、source_id、snapshot_id、created_at。仅当前账号工作区的最近 50 条已提交同步结果；授权撤销后不返回智兔记录。旧任务无追补，取消与租约丢失无质量完成记录。code 仅错误类别，不含原始值、路径或凭据。

## 质量历史查询增量（D-026、D-027）

GET /api/v1/data-quality 增加 rule_version 与 diagnostic（row/fields），旧记录可空。新增查询参数 limit（默认 20，1—50）、outcome（succeeded/failed）、source（fixture/zhitu）、cursor（上一页返回值，URL 编码后传回，最长 200 字符）。返回 next_cursor，可空。按 created_at、task_id、attempt 全部倒序进行严格小于的游标翻页；非法参数 422，格式错误的游标为 INVALID_CURSOR。每页重新检查工作区、账号、角色和样本授权。游标仅代表排序位置，不能授予读取权限。更换筛选条件须清空游标。刷新回到第一页以查看新增记录；没有固定数据库快照保证，撤销授权会使后续可见条目减少。不返回总数。

## 质量报告详情与下载（D-028）

GET /api/v1/data-quality/{task_id}/{attempt} 返回 data 中的 schema_version=1、task_id、attempt、source_id、outcome、code、rule_version、diagnostic、snapshot_id、created_at、coverage=first_failure_only。GET 同路径 /download 返回相同报告本体的 application/json 附件，不包含请求信封；Cache-Control: no-store、X-Content-Type-Options: nosniff。每次重新检查会话、snapshots.manage、当前账号/工作区和现行样本权限；未登录 401、角色不足 403、记录不存在或不在可见范围 404。成功下载写 quality_report_download 审计。不读取或导出样本内容，不声明完整质量证明。

## 工作区审计查询（D-029）

GET /api/v1/audit-events，需 audit.read（仅 admin）。参数 limit 默认 20、1—50，action 可选、1—80 字符精确匹配，cursor 可选、最长 150 字符。data.items 包含 id、actor_id（可空）、action、request_id、created_at；next_cursor 可空。按时间和 UUID 倒序游标分页，每页重新验证当前工作区与角色，未知操作返回空集合，非法参数 422。未登录 401，无权限 403。不提供密码、密钥、请求正文或登录名；未关联 workspace 的审计不在查询范围。查询本身不新增审计，避免读取产生递归噪声。

## 全部会话撤销

POST /api/v1/auth/logout-all，需有效会话及 Origin/CSRF；撤销当前账号现有全部会话并清除当前 Cookie，返回 revoked=true，写 logout_all 审计。不取消后台任务，不影响其他账号。其他客户端下一次请求返回 401，无主动广播。

## 成员角色调整

PUT /api/v1/members/{id}/role，body 为 role 和 expected_role（admin/researcher/viewer）。需 members.manage（011 中仅 admin）、Origin、CSRF。仅当前工作区已有成员；404 不可见成员，409 VERSION_CONFLICT 或 LAST_ADMIN。按工作区锁串行变更，权限在处理时重新读取，不能降级最后有效管理员。成功返回 id/role，变化写 member_role_changed 审计；不创建账户或发送邀请。

## 成员加入/移除与本地源配置

POST /members：login（已有有效账号）、role（默认 viewer）。当前工作区管理员权限，重复成员 409 MEMBER_EXISTS，未知账号 404；不创建身份或发送消息。DELETE /members/{id}：停用关系，保护最后有效管理员；重新加入前撤销旧会话。两者需 Origin/CSRF，写审计。

GET /data-sources：仅管理员，返回两种已批准本地源的 source_id、enabled、version、authorized、mode=local_sample。PUT /data-sources/{source_id}：enabled、expected_version，409 VERSION_CONFLICT，未授权智兔 404。更改和新同步提交按工作区串行；停用源的新同步返回 409 SOURCE_DISABLED。配置状态不能替代智兔实际授权；不影响已有任务和历史读取。

## POST /data-syncs/online

管理员+CSRF/Origin+已绑定个人工作区，body仅end_date（不接受其他字段）；截止日在上海时区今日之前、最近14自然日内。Idempotency-Key必填，同key不同日期409，相同日期返回原task。保留source_id=zhitu，额外online_syncs冻结窗口及requests_used。单任务最多2请求；恢复attempt不再抓取。源停用409、未绑定404。返回202 task_id，沿用任务/SSE/质量与快照查询。观察日最多8行，不能据此证明交易所日历或回测可用。

## 运维健康接口

GET /health/live公开最小存活结果。GET /health/ready仅audit.read，返回ready及database/schema/broker/artifacts布尔项；数据库异常或任一依赖检查失败503。Cache-Control:no-store；不输出版本字符串、路径、主机或凭据。就绪不包括Worker消费能力、容量和外部数据源状态。

## 就绪进程检查增量（D-035）

/health/ready 的checks追加worker/coordinator，需30秒内至少一个同角色进程心跳，缺失503；只返回布尔，不返回实例或主机。角色权限不变。心跳允许短暂陈旧，不等于任务成功。
