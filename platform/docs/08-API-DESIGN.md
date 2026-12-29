# API 设计契约

## 只走真实模型与真实数据（063，2026-12-28）

本节取代下文 016/018/019 等章节中“仅离线契约模型 / 仅 fixture 快照 / mode 仅 offline_contract”的描述。

GET `/model-catalog`（models.read）返回服务端模型目录：供应商 deepseek、型号 deepseek-flash（上下文 1,048,576、最大输出 4096、输入 2 元/百万 Token、输出 8 元/百万 Token、price_version），以及 `legacy_providers=["offline-fixture"]` 与 `endpoint_overridden`。POST `/model-configs` 的 provider/model 必须命中目录，否则 422；`offline-fixture` 配置标记 `legacy=true`、`mode=legacy_fixture`，不可重新启用（409 `MODEL_CONFIG_LEGACY`，数据库 CHECK 同时约束）。063 迁移停用全部历史模拟配置，并按原名称与输出上限生成对应 DeepSeek 配置；已有报告仍引用原配置以保持可追溯。

`QUANTAI_DEEPSEEK_BASE_URL` 只允许覆盖为本机回环的 `http://` 地址（自动化测试的 DeepSeek 兼容替身），其他值一律 `DEEPSEEK_ENDPOINT_INVALID`；`/model-usage/summary` 返回 `endpoint_overridden` 与本月实网录制、回放运行计数，前端在覆盖时显式警示结果不是真实模型输出。

模式：单股分析与联合选股 `mode ∈ {deepseek_live, replay}`，多智能体 `mode ∈ {deepseek_multi, replay}`；旧值 `offline_contract` 返回 422 `ANALYSIS_MODE_RETIRED` / `JOINT_MODE_RETIRED`，已排队的旧离线任务在 worker 中明确失败。`offline-evidence-v1` 工作流退役（`ANALYSIS_WORKFLOW_RETIRED`）；图工作流每个 model 节点都实际调用 DeepSeek（最多 3 个），按节点独立预留与结算，提示词只含证据标识。分析拒绝 fixture 快照与合成行情（`ANALYSIS_DATA_SYNTHETIC`），联合选股拒绝合成证券（`JOINT_DATA_SYNTHETIC`）。策略草稿与回测/滚动研究诊断 `mode ∈ {live, rules}`：`rules` 是基于真实指标的确定性规则输出，界面标注“不调用 AI”。

回放（replay）：实网成功的输出写入不可变的 `model_call_recordings`，键为（工作区、kind、transport、请求 SHA-256），transport 区分 `provider` 与 `loopback_test_double`，两者互不复用。回放不发起外部调用、费用为 0，报告携带 `replay` 来源（recording_id、recorded_at、source_task_id、provider、model）；无相同输入的录制时返回 `ANALYSIS_REPLAY_MISSING` / `JOINT_REPLAY_MISSING`（422）/ `MULTI_AGENT_REPLAY_MISSING`（404）。

账本：重试按尝试次数使用独立账本键（第 n>1 次为 `uuid5(call, "attempt:n")`），结算汇总本任务全部尝试的实际金额，工作区预算最多扣到预留额度。

## AI 管理治理增量（062，2026-12-28）

`live_model_calls` 增加 workspace_id、source（功能来源，`^[a-z0-9_:.-]{1,64}$`）、settlement（usage/peak_hold）与 settled_at。以任务 ID 预留时自动继承任务工作区与 `task:<operation>`；历史行按 tasks 回填，其余标 `unattributed`。供应商已受理（HTTP 2xx）的调用一律结算：有效用量按实际 Token，无可用用量按预留峰值 `peak_hold`，二者都不可释放；仅请求未被受理（网络错误、4xx/5xx）才释放预留。日报/周报摘要、策略草稿、回测与滚动研究诊断、基本面对比的实网调用在带有工作区与成员时同时受工作区研究预算（月额度与并发）约束；预留与结算在独立短事务中提交，不随业务事务回滚，也不在外部调用期间持有账本锁。

GET `/model-usage/summary`（budgets.read）：当前工作区北京时间本自然月的调用次数、已结算/在途预留金额、输入/输出 Token、按 source 与按日汇总、超过 30 分钟未结算预留的笔数与金额、共享上限总额（不披露其他工作区明细）以及研究引擎/AI 助手两个实网开关状态。GET `/model-usage` 明细增加 settlement 字段，共享上限取后端常量而非前端写死。

PUT `/model-configs/{id}/status`（models.manage，CSRF，审计 model_config_enabled/disabled）接受 `{"enabled": bool}`，不存在或跨工作区返回 404。停用只拦截新的分析/联合选股预检与提交（`MODEL_CONFIG_DISABLED`，分析与联合选股均 422；063 前联合选股为 409）；已冻结输入的任务、报告复核与历史阅读不受影响，配置本身仍不可变。GET `/model-configs` 返回 enabled、disabled_at 与分析运行引用数 analysis_runs。

## M4-C 资讯、预警与站内通知（2026-12-15）

均带/api/v1、会话/工作区/CSRF保护，news.manage/alerts.manage仅admin/researcher，资源本人私有。POST /news-imports接受fixture_version=synthetic-news-v1/v2与Idempotency-Key，返回既有news_import任务；输入固定/零外部调用，重复导入只补未有来源/修订。GET /news支持带时区as_of、instrument、label、before UUID及limit（默认20/最多50），只在可见来源集合后分页；GET /news/{id}与/{id}/export同样支持as_of，未来来源/条目不返回。发布时间、可得时间与实际采集时间分字段，摘要许可样例body=null；无任意URL/正文导入字段。

POST /alert-rules接受name/account_id及kind、instrument、threshold、comparator；kind为price_close/position_weight/cash_available/news_label。现金无instrument；持仓阈值≤1；资讯需label/lookback_days（1—30）、整数计数阈值1—20且gte；非资讯禁止标签字段。GET集合返回规则/版本/完整性，GET /{id}读本人规则；POST /{id}/versions增加parent_version_id，绑定最新父及幂等键。PUT /{id}/control接受enabled、mute_minutes（0—1440）、expected_revision，CAS冲突409，控制独立于不可变配置。

POST /alert-evaluations接受account_id、1—10不重复rule_version_ids、expected_session和expected_ledger_sha256及幂等键。冻结当前会话/账本与当日15:00+08以前可得资讯，禁止任意价格/观测值/未来日期输入。发布时账户状态变动失败ALERT_STATE_STALE，控制禁用/静默记录对应decision而不发告警。GET集合有界分页，GET /{task_id}与/{task_id}/export重验历史输入/结果/来源，返回状态/错误码/逐规则观测与处理。旧结果不随新规则或新闻增加变化。

GET /alerts（支持unacknowledged/before/limit）及/{id}给值/阈值/时点/规则版本/来源、确认状态和独立投递状态；POST /{id}/acknowledge空对象幂等确认。POST /notification-deliveries/{id}/retry接受expected_generation（1或2）和幂等键，只为failed/cancelled创建下一代通知task；不重复评估，最多3代，仅in_app。GET /notifications支持unread/before/limit；GET /{id}不标已读，POST /{id}/read空对象幂等标记。已读不确认告警、不交易。

所有集合默认20/最多50（规则最多20），ID游标分页；下载no-store并审计。无权限403、不可见404、时间/规则/账户参数边界422，其余幂等/状态/来源完整性409。所有UI与导出标synthetic/无外部调用，关键词标签不是真实情绪模型。

## M4-B 组合与再平衡（2026-12-15）

均带/api/v1；portfolios.manage仅admin/researcher，组合、账户、计划与研究源按当前工作区/本人隔离。POST /portfolios接受name、account_id与Idempotency-Key；GET集合最多本人20项并返回integrity_valid，以及绑定账户名称、as_of、权益、现金、持仓数、价格口径与最新目标ID。GET /portfolios/{id}读绑定账户时点、净值、现金、持仓与最新目标ID。

POST /portfolios/{id}/targets接受parent_version_id、weights（绑定账户可交易标的：SYNTH_0—3 或 CN:SH/SZ/BJ 代码；正权重最多6位小数，总和≤1，空表示全现金）、max_weight（默认0.6）、max_turnover（默认1，最大2）、可选source_draft_id/excluded_instruments/acknowledge_cross_dataset与幂等键。第一个版本无父，其后必须最新父；不同输入同键409。GET同集合最多50版本及integrity_valid，GET /portfolio-targets/{id}重验不可变配置、直接父SHA和草稿来源。源采用项必须是原草稿子集，未采用项显式排除；跨数据集必须确认，未来日期在计划中阻塞执行。

POST /portfolios/{id}/plans接受target_version_id、expected_session、expected_ledger_sha256及幂等键，拒绝待推进/开放委托/错误状态；冻结当前收盘价、权益/持仓、规则/快照/账本、具体版本。返回按100股向下取整的差额、费用预留、换手、当前已知量容量和阻塞原因，不创建委托。买入预留只对照当前可用现金，不得计入尚未成交的卖出回款；新计划报告写入 sell_proceeds_pending 与算法 close-weight-lot-floor-cash-reserve-v2。建议股数超过参与率容量记 PORTFOLIO_CAPACITY_LIMIT 并阻塞。缺少 sell_proceeds_pending 的历史冻结计划按 v1 报告重建校验，保持可读。GET同集合limit默认20/最多50、before UUID，返回next_cursor/完整性/动态状态；GET /rebalance-plans/{id}、GET /{id}/export返回同一可复核报告/摘要/来源/回执，JSON下载no-store并审计。

GET /portfolios/{id}/risk、/optimize、/attribution 使用绑定模拟账户冻结快照，行情截断到账户 as_of，价格口径与账户一致。风险默认按当前持仓权重，同时返回目标权重假想组合与偏离；无持仓且无目标时不编造等权。收益样本少于20日不年化收益/夏普。优化沿用研究目标权重，样本不足30个收益日返回409。

POST /rebalance-plans/{id}/confirm接受plan_sha256与Idempotency-Key。须仍为ready，账户变化/既有委托/推进中拒绝。整批原子调用M4-A委托服务，绑定UUID5(plan,instrument)客户键，每计划最多一次确认；不同重放键也绑定原计划，跨计划同键409。成功201，幂等重放200；仅预留，不撮合。后续用既有paper会话接口推进。状态ready/blocked/stale/no_changes/confirmed；不可见404、角色403、权重/源选择边界422，其他冲突/完整性409。无任意报价/历史日期注入字段。

## M4-A 模拟交易增量（2026-12-15）

均带/api/v1前缀、会话/工作区/CSRF保护。paper.manage仅admin/researcher且账户私有；paper.rules.manage仅admin。GET/POST /paper-rules列出最近50不可变版本/创建版本，配置fee_rate（0—0.01）、minimum_fee（0—100）、participation（0.01—0.5），固定100股、T+1、CNY、撮合算法和限制。无旧规则更新接口。

POST /paper-accounts接受name、rule_id、initial_cash（1000—10000000）、seed（0—100000整数）、可选 pit_dataset_id、max_sessions 与 mode（replay/forward，缺省 replay）及Idempotency-Key。合成账户保存冻结样本并位于会话0；PIT 账户按不复权日线建账。前瞻模式从最后交易日开账，同步后续行情不改变审计摘要。同键同输入复用、不同输入409。GET集合limit默认20/最多50、before UUID，返回integrity_valid/next_cursor。GET /paper-accounts/{id}返回现金/预留/可用/收盘权益、全市场 positions、非零 holdings、tradable、最近50委托、当日bar、规则/快照/账本摘要、mode/price_basis及pending_task_id；不返回未来bar。GET /{id}/performance 与 /{id}/risk 返回净值、回撤、成交与公司行动。POST /{id}/sync 仅前瞻账户可追加后续交易日。

POST /paper-accounts/{id}/orders接受instrument（SYNTH_0—3 或 CN:SH/SZ/BJ 代码）、side（buy/sell）、quantity（100—100000且100倍数）、limit_price（正数至100000，最多4位小数）、tif（DAY/GTC）与Idempotency-Key（作为client_order_id），提交原子预留。PIT 账户提交时拒绝停牌、ST 买入和超出涨跌停的限价；v2 规则下未成交卖单的预估回款计入买入可用资金。GET同路径按before sequence及limit分页。POST /orders/{order_id}/cancel接受空对象，只释放未成交部分；已撤重复200，其余终态409。价格/日期/任意行情输入等额外字段422。

POST /paper-accounts/{id}/steps接受expected_session及Idempotency-Key，创建既有paper_step任务，只处理下一会话。待推进期间禁止订单修改；不同key并发推进409，旧键重投仍返回原任务。通用/tasks的详情、事件、取消和租约恢复适用；无自动重复下单或手工历史重定价。末会话关闭时剩余GTC也失效。

GET /{id}/ledger按before seq/limit（默认50、最多100）倒序分页。GET /{id}/export无缓存JSON附件并审计，含完整账本/订单/成交及visible_history（日期不晚于当前会话），可按bar_sha256核对成交证据。GET不运行撮合。源/规则/账本/批次损坏409，列表标无效；不可见404/无权限403；资金/可卖量/样本结束/数量边界422，幂等/会话/待处理冲突409。接口返回货币为6位十进制字符串。

## M3-C 联合选股增量（2026-12-14）

均带/api/v1前缀。GET/POST /joint-mappings、GET /joint-mappings/{id}管理不可变映射；POST仅管理员，读取/联合操作需joint.manage（admin/researcher）。映射包含量化权重、三个事实标签分、公式版本、舍入规则与SHA。没有修改/删除旧版本接口。

POST /joint-screens/precheck接收prediction_id、mapping_version_id、model_config_version_id、as_of、candidate_limit（严格整数1—5）、language（zh/en）、mode（仅offline_contract）；验证同一冻结预测的最后日期、完整股票池/来源/预算，返回10分钟单次令牌、输入摘要、全部原排名、所选数量、输出Token上限与零价估算。POST /joint-screens增加precheck_token及Idempotency-Key，原子消费并建立父任务和有界子任务；预算策略变化或输入变化拒绝，重复同键同输入返回原任务。

GET /joint-screens、GET /joint-screens/{id}、GET /joint-screens/{id}/export读取本人当前空间运行；集合limit默认20/最多50，before为UUID游标，返回next_cursor、integrity_valid与评估阶段。详情/JSON导出保留全部候选、原始分/名次、映射版本、证据、子状态/摘要、null及缺失原因；GET不发起引擎调用。导出无缓存并审计。源/结果损坏409，列表显示无效。POST /joint-screens/{id}/cancel及既有任务取消接口联动子项，迟到结果受父状态/租约/fencing拒绝。

POST /joint-screens/{id}/drafts接收有序instruments及Idempotency-Key，只允许已评估候选，无重复；GET /joint-drafts（同样分页）、GET /joint-drafts/{id}复验草稿和原报告。保存executable=false、选中顺序、原候选数据和来源摘要；合成标识不写正式自选，也不自动启动回测。不可见资源404，无角色权限403，预算或选择边界422，其余预检/完整性冲突409。

## M3-B 版本回测与比较增量（2026-12-14）

实现以[正式交接书](CLAUDE-M3-B-HANDOFF.md)第4节为准，均带/api/v1前缀。GET/POST /strategies/{family_id}/versions、GET /strategy-versions/{id}提供不可变版本。POST /strategies保留旧规则接口，新增prediction_topk_dropout与prediction_id；返回strategy_version_id，原id/version_id语义不变。

POST /backtests和/prediction-backtests增量接受strategy_version_id；与旧strategy_id/prediction_id互斥，矛盾引用422。版本规则回测明确engine，排名仅Qlib。GET /backtests/{task_id}及/prediction-backtests/{task_id}给统一运行描述；同名/reproductions子路由接受空对象与Idempotency-Key，复现固定输入新建run；/cancel沿用各计算权限及所有者限制。

POST /backtest-comparisons接受2—8个有序runs[{kind,run_id}]与Idempotency-Key，kind为backtest或prediction_backtest；只比较成功run，不隐式启动计算。GET集合以limit（1—50）和before（UUID游标）有界分页，返回next_cursor及integrity_valid；GET /{id}和/{id}/export重验报告及引用。来源损坏列表标记无效，详情/导出409；无权限或不可见资源按原401/403/404约定。同键不同输入409。

管理员管理策略版本；研究员可读获授权版本和操作本人运行/比较；comparisons.manage仅赋admin/researcher，不扩大审计/成员/模型凭据权限。历史manifest缺项标不可比；原环境不兼容可读完整报告但拒绝复现。比较JSON含创建信息、源摘要/manifest、metric schema、null/reason、差异和限制，不含服务端绝对路径或凭据。

## M1 个人自选接口（2026-12-13）

沿用当前样本的 snapshots.manage 权限，按会话工作区和账号隔离。写入均验证 Origin 和会话 CSRF。权限不足返回 403，不可见的分组或证券返回 404。组名和备注按纯文本处理，审计不记录其内容。

- GET /api/v1/watchlists 返回 workspace_id 与个人分组 items。每组有 id、name 和成员 items。每个成员含 instrument_id、local_symbol、market、note、etag、quote。quote 复用最近日线的原价字段、日期、来源、币种和快照 ID。无有效报价时为 null，已失去来源授权的证券不返回。
- POST /api/v1/watchlists 接收 name（去除两端空白后非空，原输入最多 64 字符）和可选 workspace_id 校验，创建成功 201，同名 409 GROUP_EXISTS。
- PUT /api/v1/watchlists/{id}/items/{instrument_id} 接收 note（最多 500 字符，默认空）。首次加入无需版本，成功返回 200 和 ETag。相同内容重发不重复插入。修改现有备注或 DELETE 同路径移除现有成员须携带 If-Match，值为带双引号的成员 etag。版本冲突返回 409 VERSION_CONFLICT，移除成功或已不存在返回 204。

D-058（2026-12-29）更新：读取为 `market.read`，分组与成员写入改为 `watchlists.manage`（admin、researcher）。成员新增 name、industry、lake_id、added_at；quote 优先取较新的 PIT 数据湖日线或冻结快照，不发起网络抓取。

## 市场行情接口（2026-12-29，D-058）

均需 `market.read`。收盘行情来自 PIT 数据湖，restrictions 为 `scraped_public_unlicensed`、`personal_only`。

- GET /api/v1/market/quotes：query、market、board、industry、sort、order、page、page_size（≤100）、include_delisted、exclude_st、ids（≤100）。服务端筛选、排序（空值置后）与分页。
- GET /api/v1/market/summary?top_n=5..20：指数、市场广度、行业板块、涨跌与成交榜、资金流与两融汇总。
- GET /api/v1/market/resolve?key=：将 `CN:SH:600519`、`600519.SH` 或唯一代码解析为工作区 instrument_id。
- GET /api/v1/market/stocks/{instrument_id}：报价、生命周期、截面分位、估值历史、PIT 财报、资金流、两融与同行业个股。
- GET /api/v1/market/stocks/{instrument_id}/kline?basis=qfq|hfq|raw&start&end：本地复权日线及除权、代码变更事件。
- GET /api/v1/market/compare?ids=（2–6）&days=5..750：后复权相对收益。
- GET /api/v1/market/live-quotes?ids=（≤50）：按需批量报价，仅授权工作区可用。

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

管理员+CSRF/Origin+已绑定个人工作区，body为end_date（必填）与可选start_date（默认end−13天，窗口≤14自然日）。截止日在上海时区今日之前、最近14自然日内；start早于/晚于end或窗口过大422。Idempotency-Key必填，同key不同日期409，相同日期返回原task。保留source_id=zhitu，额外online_syncs冻结窗口及requests_used。单任务最多2请求；恢复attempt不再抓取。源停用409、未绑定404。返回202 task_id，沿用任务/SSE/质量与快照查询。

首轮（无既有快照）发布最近8个观测日；存在既有快照时按日期并集增量合并，重叠日期沿用既有行，证券/别名 ID 复用，清单标记 merged 及 base_sha256，合并上限 MAX_ONLINE_ROWS=250。仍不能据此证明交易所日历或回测可用。

## 运维健康接口

GET /health/live公开最小存活结果。GET /health/ready仅audit.read，返回ready及database/schema/broker/artifacts布尔项；数据库异常或任一依赖检查失败503。Cache-Control:no-store；不输出版本字符串、路径、主机或凭据。就绪不包括Worker消费能力、容量和外部数据源状态。

## 就绪进程检查增量（D-035）

/health/ready 的checks追加worker/coordinator，需30秒内至少一个同角色进程心跳，缺失503；只返回布尔，不返回实例或主机。角色权限不变。心跳允许短暂陈旧，不等于任务成功。

## M1失败统计任务手动重试（2026-12-14）

POST /api/v1/tasks/{id}/retries接收expected_attempt（严格整数1—3），继承summary鉴权、当前工作区/提交人隔离、Origin/CSRF。仅失败且source_id为空的统计任务可重试，累计attempt少于3；持行锁核对原attempt，再使用原输入创建下一attempt及outbox/queued事件，清除当前错误与结束时间，审计task_retry。成功202；不可见404；状态、attempt冲突、同步任务或次数耗尽409 TASK_RETRY_UNAVAILABLE。不改变原输入、创建时间和统计截止点。任务响应新增can_retry，由服务端决定操作入口。数据同步及在线任务不开放手动重试。

## M1任务列表筛选（2026-12-14）

GET /api/v1/tasks新增可选status与operation查询参数。status仅允许queued/running/cancel_requested/succeeded/failed/cancelled；operation仅允许login_summary/data_sync，未知值与空字符串422。不传参数保留原语义。鉴权、工作区及提交人隔离不变，先筛选再按创建时间倒序取20条。页面新增双语状态与类型组合筛选，切换清除旧列表并重新请求；SSE状态离开当前筛选时重新读取。

## M1任务历史游标（2026-12-14）

GET /api/v1/tasks增加可选cursor，格式为带时区created_at与任务UUID以|连接（URL编码传输），最多200字符。响应data新增next_cursor，最多20项，多取一项判定是否还有后页；无后页为null。排序沿用created_at降序、UUID升序，对相同时间按UUID严格向后读取。无时区、非法UUID、空或损坏游标422。状态/类型筛选与当前工作区/提交人条件始终共同生效。游标不是授权凭据，也不是跨请求数据库快照；期间任务状态变化可改变筛选结果。

## M2-01 本机离线模型配置

新增016_model_configs迁移。GET/POST /api/v1/model-configs：管理员创建、管理员/研究者读取当前工作区最近50项，只读角色无访问权限。每项UUID同时为不可变配置版本ID；规范化输入SHA-256唯一，同工作区相同内容重用已有版本，参数变化创建新记录；创建写审计。

目前只允许offline-fixture / contract-fixture-v1，max_output_tokens为64—4096整数。禁止额外字段，不接受密钥或任意endpoint，不执行模型测试或联网调用。这是离线契约配置，不是真实AI分析能力。真实模型、凭据管理、价格与原子预算预留尚待后续实现。

## M2-02 预算与分析预检（017/018）

GET/PUT /api/v1/budgets：工作区UTC自然月CNY额度及并发上限（1—4），管理员写、管理员/研究者读；expected_version防覆盖。金额为Decimal，接口返回十进制字符串。月度actual按预留归属月份统计，pending包含所有月份未释放责任；降额不删除历史或在途记录。

research_budgets.reserve/finish为内部事务接口，预算行锁串行准入与结算，幂等键绑定输入摘要/金额/价格版本，成功结算不超过预留，取消未发生调用时释放；终态不可改写。合成非零金额并发专项验证账本约束，不表示真实供应商计价或费用核对完成。真实调用前仍需价格版本、费用上限与密钥管理。

POST /api/v1/analyses/precheck：instrument_id、dataset_version_id、model_config_version_id、as_of、language，workflow_version_id仅offline-evidence-v1，mode仅offline_contract。只准入fixture，校验文件摘要、证券归属、配置工作区与快照末日。固定输入包含模型摘要、数据SHA、离线零价格版本和可得时间未证明标记。返回10分钟令牌及输入摘要，库中只存令牌SHA；预检不预留资金。consume为未来提交端使用的内部钩子，重新验证输入/文件/预算版本并在同一事务中预留；无公开提交或结算API。调用者必须把任务持久化与consume置于同一事务，取消必须确认未发生成本才释放。

当前不是历史PIT分析，不允许个人查看智兔样本转为AI输入；不调用DeepSeek或其他外部模型。GET /usage、真实价格管理、任务关联与Worker结算尚待开发。正式页面提供预算配置与合成快照预检；预检页目前仅对有快照管理权限的分析用户显示。前端预检结果不提供提交能力，提交闭环将在后续接入。

## 离线分析任务（019）

POST /analyses：预检输入+precheck_token，Idempotency-Key UUID；同工作区/提交人/键复用同任务，输入变化409。消费预检、预算预留、analysis任务/outbox在同事务。GET /tasks支持operation=analysis；既有详情返回离线报告结果和事件。取消沿用任务API；当前分析无手动重试。Worker使用确定性离线契约报告，不是TradingAgents或DeepSeek执行；报告标synthetic=true、engine=deterministic-contract-scaffold、external_calls=0。引用输入和证据摘要，不提供投资推断。任务成功、失败、取消及租约耗尽联动预算终态；仅适用于无外部调用的当前模式，未来供应商在途费用不得直接按取消释放。

## 报告查询与导出（M2 本机）

GET /api/v1/reports?cursor：返回items（id/run_id/created_at/sha256）与next_cursor，每页20条，按创建时间倒序/UUID正序。GET /reports/{id}返回report及引用，GET /reports/{id}/download返回相同对象JSON附件并审计research_report_download。角色需models.read，资源还须属于当前工作区及当前提交人；404不区分缺失/不可见。报告ID为analysis任务ID，仅成功任务可读；SHA校验失败409 REPORT_INTEGRITY_FAILED，缓存禁用。当前只展示offline_research_report合成契约schema，不支持真实分析或报告版本编辑，独立保存版本由任务结果摘要固定。列表若含损坏报告整页拒绝返回，避免无提示跳过。

## TradingAgents 离线工作流 v2

默认workflow_version_id改为offline-evidence-v2，v1继续兼容。v2输入固定engine_commit和output_token_limit，实际运行M0已有TradingAgents构建及其离线替身transport；报告engine=TradingAgents，engine_result含固定提交/usage/events与external_calls=0。v2缺少实际引擎结果时拒绝发布，不静默退回确定性报告。平台任务SSE不转发上游Token，仅保存报告中的事件摘要。真实模型、联网工具和行情研究授权仍关闭。

### M2 本机策略来源引用（2026-12-14）

POST /api/v1/strategies 可选 source_report_id（UUID）。仅可引用当前工作区、当前用户的成功分析报告；通过既有报告摘要校验后冻结 provenance（report_id/report_sha256/dataset_version_id/dataset_sha256/instrument_id/as_of）。缺失或越权返回409 STRATEGY_REPORT_MISSING，摘要损坏返回409 REPORT_INTEGRITY_FAILED。来源参与不可变策略版本摘要，不同来源形成不同版本。策略列表和回测结果保留引用元数据，不附带报告正文，也不授予报告读取权限。来源引用不是回测行情输入：现有 baseline/Qlib 各自仍为合成探索数据路径。

### 来源策略的实际回测输入（2026-12-14）

带provenance的策略使用原报告dataset_version_id对应的fixture Parquet，不跟随当前快照头；提交与执行均验证artifact、数据摘要、证券及as_of。规则基线读取raw OHLC与volume_shares，返回input_evidence。会话少于window+2返回409 BACKTEST_EVIDENCE_TOO_SHORT。来源策略请求Qlib当前返回409 QLIB_EVIDENCE_COVERAGE_UNAVAILABLE：现有研究fixture只有3会话，尚未实现该输入路径的Qlib覆盖。无来源策略保留原合成宇宙/Qlib实验输入，不自动切换来源策略的数据。

### 长合成研究快照与同证据Qlib（2026-12-14）

POST /api/v1/data-syncs新增fixture_version=fixture-v1|fixture-v2，默认v1，v2仅source_id=fixture可用。v2为48个合成会话，任务持久化版本并纳入幂等摘要。来源报告策略的Qlib现在使用原快照数据，要求至少window+3会话；input_evidence标明原快照、摘要及截止日，snapshot_version为转换后的Qlib版本，两者用途不同。旧短样本继续409拒绝。

### M2 工作台与股票证据读取（2026-12-14）

GET /api/v1/research-summary要求analyses.submit，按当前用户及工作区聚合reports/backtests/screens/analyses总数，不使用分页列表长度。GET /api/v1/research-evidence/{snapshot_id}同样要求analyses.submit，仅返回当前工作区已校验fixture快照的原始日线详情；越空间或非fixture返回404，损坏返回409。该只读接口允许研究员核对证据，不授予数据源配置、导入或真实行情读取权限。
