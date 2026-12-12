# API 设计契约

## 公共协议

基路径 `/api/v1`，JSON UTF-8。本文为设计，不是已运行的 OpenAPI 服务。ID 为 UUID；证券显示码与外部 provider_symbol 不代替 instrument_id。认证/CSRF 见 06；所有资源按当前会话的 workspace membership 鉴权，workspace 切换必须由服务端核实。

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
