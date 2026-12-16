# 数据模型与存储设计

## M4-C 合成资讯、规则与独立站内投递（031，2026-12-15）

news_items按本人/工作区及双语内容SHA去重，存正文留存类别、证券关联与固定字典标签/覆盖/SHA；news_sources保留每个publisher/URI、发布时间/可得时间/首次采集时间及原内容引用，内容修订新建item。news_imports固定任务输入与SHA，news_import_members保留导入到来源的关系。无用户URL抓取路径。

alert_rules保存本人账户绑定、不可变身份与独立启用/静默/CAS修订；alert_rule_versions保存最多20个不可变配置及父摘要；alert_evaluations关联既有task并冻结具体版本/账户/当时可见资讯；alerts按本人/版本/观测来源键唯一，保存值/阈值/时点/源与独立确认时间。价格观测不因无关现金预留重复触发，资讯按canonical item计数，不按转载来源数。

notification_deliveries每告警唯一，指向当前代task（最多3）；notification_jobs保存每代冻结输入/源摘要；notifications以delivery唯一，payload/SHA与read_at分离。告警/初代投递task/outbox同事务；投递另一个task执行，只写站内inbox。失败/取消/重试不回滚已成功评估，不重复研究或模拟单。每代仍复用attempt/租约/fencing，有限人工重试用期望代次及幂等键。

评估与导入发布顺序task→workspace→paper共享锁；控制/提交顺序workspace→规则/账户，纸上撮合不反向锁workspace。评估发布再次验证当前账户与控制，历史读取仅验证冻结账本头仍在已审计链、旧规则及原资讯来源，不随新导入/新版本改旧报告。GET/导出无任务/告警/投递副作用。031空库可降级，已有导入/规则/评估时拒绝降级，回退恢复升级前一致性备份；常驻库未升级。

## M4-B 组合版本与确认批次（030，2026-12-15）

portfolios保存本人工作区组合、固定模拟账户及创建键/输入摘要；portfolio_targets保存有序不可变目标版本、父引用/摘要、权重/约束/研究来源及幂等键；rebalance_plans保存具体目标版本与当日账户/规则/行情/账本状态、纯计算建议与各自SHA；rebalance_confirmations每计划唯一，保存前后账本/来源与订单回执；rebalance_confirmation_keys将每个成功确认或重放键绑定原计划，避免换键重放后再跨计划复用。

修改按workspace→portfolio/plan→paper_account顺序串行；paper服务不反向锁组合或workspace。确认在同一事务和账户锁内调用既有paper.submit_order，独立校验所有权/规则/预留，批次任一失败全回滚；不新增撮合/任务状态机。确认不推进时钟。读取使用共享锁与源图/冻结输入重算，当前状态变动只将旧建议标stale，不改原报告；已确认历史仍返回原回执并核对真实订单。

权重版本最多50、本人组合最多20；计划列表20/最多50分页。组合/版本/建议读取与导出均不下单。旧目标不随新版本改变；直接父摘要、研究草稿/报告/模型预测、模拟账本与订单引用损坏时拒绝。030空库可升降级；已有组合历史则拒绝降级，恢复升级前一致性备份回退，不删历史绕过。常驻库未升级。

## M4-A 模拟账户与账本（029，2026-12-15）

paper_rules保存工作区不可变规则/算法版本/限制与SHA；paper_accounts保存本人账户、初始/当前虚拟现金、固定规则摘要、合成快照/摘要、当前会话及创建幂等键。paper_orders保存client_order_id、原请求摘要、限价/数量/DAY或GTC、累计成交/预留与状态，sequence给确定性委托优先顺序。paper_steps关联既有tasks与固定expected_session；paper_fills每委托/会话唯一，带原行情bar摘要、规则/快照与费用；paper_lots逐买入成交保存可卖会话和剩余股数。paper_ledger以account+seq主键，payload+哈希链记录现金/预留/股数变化、委托/成交及会话关闭；数据库trigger拒绝UPDATE/DELETE。

账户行锁串行化修改，读取FOR SHARE保证多表一致视图；账户创建另锁workspace防数量竞争。推进任务持task锁后锁account；普通账户修改不锁旧task，待推进状态从MVCC查询，避免反向锁。实际撮合通过tasks.finish的publish，在同事务写成交/批次/现金/账本/会话/任务结果，再次验证fencing和租约；异常回滚全部账户效应，重投不重复成交。推进期间冻结委托修改。

独立审计重放账本哈希、现金/每委托预留/卖出预留，核对成交费用、原bar、共享量上限和原委托，按可卖会话重放FIFO批次，拒绝同总股数但批次余额被交换。详情、历史、写入和导出均重验。默认每人20账户、每账户200委托/50开放委托，订单/账本分页最多100条；账户详情默认最近50订单，导出保留完整订单/账本/成交与不晚于当前会话的行情。

空库029可降级再升级；存在模拟账户或规则历史时拒绝降级，回退须恢复升级前一致性备份。源冻结在账户内而不跟随数据头；仅SYNTH合成身份，不绑定真实券商或资金。常驻库未升级。

## M3-C 联合选股增量（028，2026-12-14）

joint_mappings保存工作区不可变映射配置与摘要；joint_prechecks保存令牌摘要、输入/预算版本、10分钟有效期和消费时间。joint_runs以既有tasks.id为主键，冻结输入与摘要；joint_children保存子任务、父任务、原排名位置、最晚as_of的证据及预算预留引用。joint_drafts保存个人不可执行草稿、父报告、选择顺序/来源/摘要及幂等键。权限为joint.manage与joint.mapping.manage，不新增调度或计费引擎。

既有tasks增加joint_screen/joint_evaluate操作，复用attempt/fencing/outbox/events/results。父任务等候期间保持queued且展示evaluating；全部子项终态后由幂等reconcile生成父outbox，独立聚合。普通运行/取消统一parent→child→budget锁序；租约回收提交后再reconcile。失败子项无联合分，预算在最终失败/取消/租约耗尽时释放，成功按离线零价结算。

常驻库未升级。空库028可降至base再升head；存在联合映射/运行/草稿时028拒绝降级，必须恢复升级前一致性备份，不删除研究历史绕过保护。详情/导出/草稿读取重新校验原预测、模型、快照、映射和子结果摘要；历史引擎清单冻结保留，执行阶段要求当前引擎匹配。恢复演练需验证联合结果及草稿的应用读取。

## M3-B 策略版本与比较增量（2026-12-14）

027_strategy_comparisons保留strategies.id作为稳定系列；扩展kind为规则/冻结预测排名。strategy_versions保存独立不可变版本、序号、parent_id、配置和sha256，按系列/序号及系列/内容摘要唯一；strategy_version_keys保存工作区/用户/幂等键与请求摘要。

versioned_runs以既有task_id为主键关联具体version_id，保存frozen_input/input_sha256及reproduced_from；普通与预测回测仍使用既有tasks/backtests/prediction_backtests，不重建队列。输入包含冻结行情/预测/来源和环境；结果manifest、指标及摘要沿用task_results持久化。

backtest_comparisons按工作区/owner/幂等键唯一，保存请求摘要、有序成员/来源结果摘要、指标/曲线/可比性/限制及报告摘要。查询与导出校验来源，列表显示完整性状态。027回填旧策略v1，不重写历史任务；非空版本/比较历史拒绝破坏性降级。迁移与回滚见[M3-B结算](M3-B-CLOSEOUT.md)。

## M1 个人自选（2026-12-13）

006_watchlists 为 watchlists 保存工作区、所有者、组名与创建时间。同工作区同用户的组名唯一。watchlist_items 以分组和证券 UUID 为联合主键，通过两条工作区联合外键防止跨空间关联。每条成员记录保存备注、加入时间和 UUID 版本标记。修改备注会轮换标记，未变更的重复写入保留标记。

自选成员只引用证券身份。价格与来源按读取时已授权的当前快照计算，详情链接使用该次返回的快照 UUID。移除成员不会删除证券、行情或历史研究。降级至 005 会移除自选分组与备注，操作前需备份。

## M1 历史日线读取（2026-12-13）

沿用 004_snapshots 与 005_reference，不增加重复行情表。用 workspace_id、instrument_id 和 snapshot_id 定位 snapshot_reference，取固定的 instrument_aliases、calendar_versions、artifacts，并复核清单与 Parquet 散列。省略快照时限当前引用。读取按市场交易日期过滤，原价取 raw_*，等比后复权取 br_*，两者共享 volume_shares 和 amount_cny。昨收使用对应列，不能用上一行替代。API 用十进制字符串传递原文件中的数值，不补造上游精度。available_at 保持未知，采集和入库时间各自独立。

## M1 证券标识与会话版本（2026-12-13）

005_reference 使用 PostgreSQL 的 btree_gist。instruments 以 UUID 标识工作区内一次证券身份，instrument_aliases 保存供应商代码与有效期。两表分别对同工作区的交易所加本地代码、供应商加外部代码建立排斥约束，日期区间两端均包含。当前 valid_from 和 valid_to 仅表示样本可映射范围，实际上市退市日未知。真实样本的 status 为 unknown。

calendar_versions 以市场、来源、时区和有序会话的规范化 SHA-256 在工作区内去重。calendar_sessions 以版本和市场日期为主键，segments 保存 UTC 半开区间。snapshot_reference 用联合外键约束快照、别名和日历的来源及工作区，发布时在同一事务写入。旧快照复用同一版本重新导入时可补建引用，不修改已有清单。降级会移除这些关系及版本记录，保留快照和可能共享的扩展。

## M1 本地样本发布（2026-12-13）

004_snapshots 扩展 tasks.operation 与 source_id，统计和同步各有输入约束。artifacts 由 UUID 标识，复合外键指向所属工作区任务及具体执行。snapshots 的 workspace_id、source_id、version 唯一，version 为规范化 manifest.json 的 SHA-256，清单内含 bars.parquet 摘要、大小、来源、覆盖、单位和使用限制。snapshot_heads 按工作区和来源保存当前引用，联合外键校验归属。相同版本复用首次产物，后续任务结果引用同一快照。

写入工作区和产物 UUID 组成的独占目录，先 Parquet 后清单。复读校验、当前引用更新与任务终态在一次数据库事务中完成。回滚可能遗留未登记目录，读取仅以数据库索引定位。存在数据同步任务时阻止直接降级，以免丢失来源和历史关联。

## M1 取消、批次与事件游标（2026-12-13）

迁移 003_task_control 为 tasks 增加 cancel_requested、cancelled 状态、受限原因码 cancel_reason、batch_id 和 event_seq。task_attempts 增加 cancelled。升级时按已有事件最大序号回填游标。此后任务行上的 event_seq 与事件写入同一事务，历史事件删除后序号仍单调。取消请求、结果提交与超时回收锁定同一任务行。排队时直接取消，执行中先停止接受结果，待 Worker 确认或租约失效再结束。不会为取消任务另开执行。

task_batches 按工作区、提交人和幂等键唯一，子任务通过三列联合外键绑定归属，batch_id 与 days 联合唯一。每个周期有独立任务、执行、事件和结果，父批次按子任务当前状态聚合。降级丢失批次关系、游标和取消原因，将取消中及已取消映射为 failed / CANCELLED。升级前备份并暂停旧 Worker。

## M1 任务持久化（2026-12-13）

迁移 002_tasks 在身份库上增加 tasks、task_attempts、task_events、outbox、task_results，并给 admin 增加 audit.summary。小型统计任务与运行一一对应，run_id 放在 tasks。唯一约束覆盖工作区、发起人、操作和幂等键，规范化输入为统计类型、版本和天数。创建时间冻结统计窗口终点。

每次执行有独立递增令牌和租约，任务行锁串行化认领、续租、回收与提交。task_events 在同一事务按任务递增编号。outbox 每次执行仅一条投递记录，只有当前排队中的执行可重投。task_results 以 task_id 为主键，保存 JSONB 统计及规范化 JSON 的 SHA-256，引用对应执行。该表仅用于小型结构化结果，文件型 artifact、结果通知 outbox 和消费回执仍待实施。

## M1 身份基础（2026-12-13）

Alembic 001_identity 已实现 users、workspaces、memberships、roles、role_permissions、sessions、login_limits 和 audit_events。具体 DDL 以 backend/migrations/versions/001_identity.py 为准，下文其他表仍为规划。用户和工作区用 active 表示可用状态，角色以稳定 code 为键。会话用联合外键关联成员关系，删除当前成员关系时级联失效。密码使用 Argon2id，随机会话令牌和 CSRF 值仅保存 SHA-256 摘要。登录限流使用散列分桶，审计仅写 actor、workspace、action、request_id、时间和主键。生产留存及清理策略待补齐。

## M0 实验落地说明（2026-12-13）

CN 个人评估报告保存在 `.tmp/m0-cn-workflow/runs/<id>/verification.json`。真实异步取消后，上游执行状态可停在 `running`，未来任务表应以平台接收到的取消、当前 attempt 和提交校验为准。评估保存上游状态作为诊断字段。正式数据库、任务租约和持久化还待实施。见 D-015。

模型回测实验的 `predictions.parquet` 以会话日和证券为索引，带分数、模型散列、特征版本、快照版本与 `available_at`。`evaluation.parquet` 单独保留事后测试标签，模型文本和标准化参数独立落盘。每次完整实验保存两次独立运行的 MLflow recorder、订单、持仓、曲线与产物散列。正式表设计见下文，实验编排与边界见 D-014。

TradingAgents 实验将引擎事件写入独立的本地 `events.json`，`verification.json` 记录事件数、最终状态、退出码、引擎提交和文件哈希。原始 `seq` 的范围是引擎 session，与未来任务 attempt、平台任务事件 seq 分开。因触顶可发 `turn.completed`，正式任务终态应依据验证后的 outcome 记录。持久化、幂等、防止重复投递与 SSE 重放仍为设计。见 D-013。

真实样本快照位于 `.tmp/zhitu-history/snapshots/<version>/`。`bars.parquet` 保留交易日、证券映射、不复权和等比后复权各自 OHLC/昨收、供应商 `v`、精确股数及成交额。`manifest.json` 引用两个原始响应及各自抓取时间，记录版本、字段、哈希和真实行情限制。历史 `available_at` 未提供。原生 Qlib 特征可能经 float32 舍入，精确股数回查 Parquet。见 D-012。

正式数据库仍为下述设计，未建立表或 migration。离线量化实验在 `.tmp/m0-qlib-pipeline/snapshots/<version>/` 保存 bars.parquet、CSV、Qlib provider 和 manifest.json；包含输入/转换器 SHA-256、config、pyqlib 版本、每个文件 hash。证券仅 SYNTH_*，价格 raw CNY、volume 股、factor=1，日期为无时区会话日，解释时区 Asia/Shanghai。未知单位、重复日期、非有限值、坏 OHLC、跨证券缺会话拒绝转换。

快照独占版本目录、manifest 最后写入，缺失/不完整/hash 不符拒读，已有版本不覆盖。非正式并发发布服务。runs 下合成曲线、订单、逐日持仓、verification 单独记录限制和适配器/依赖锁/产物 hash；重跑可覆盖实验报告，不覆盖数据。此格式不是生产 published snapshot schema；PIT/历史成分/规则等仍待验证。详见 D-011、PROGRESS。

## 公共约定

以下是逻辑和约束设计，已实施范围见首节。业务表主键 UUID；多 workspace 资源带 workspace_id，外键和唯一约束同时保护归属；服务层鉴权不可省略。时间戳 timestamptz/UTC，trade_date 和 report_period 为市场语义 date；金融金额/数量用 Decimal，币种/单位显式，特征可用浮点并记录 NaN 策略。所有时间范围采用明确边界，API 区间约定见 08。

版本表 version_id 不可变，owner 表保留名称/归档状态；被 run 引用版本不级联删除。表的 created_at/updated_at 不替代金融数据可得时间。敏感字段采用 secret_ref 或加密 blob，读取 API 不返回明文。

## 身份与基础配置

- workspaces(id,name,status)、users(id,login,password_hash,status)、memberships(workspace_id,user_id,role_id)，唯一 workspace+user；roles/permissions 管稳定权限码。
- sessions(id,user_id,expires_at,revoked_at,csrf_digest)；preferences(user_id,workspace_id,locale,timezone,theme,display_options)。
- secrets(id,workspace_id,provider,encrypted_value,key_version,status)，审计保留写入者及轮换时间但不记录值。
- audit_events(id,workspace_id,actor_id,action,resource_type,resource_id,request_id,created_at,redacted_diff)，append-only。

## 证券、日历与时点数据

- instruments(id,exchange,local_symbol,asset_type,currency,listed_on,delisted_on,status)。exchange+local_symbol+有效区间用于识别代码复用，历史身份按 id 保持。使用内部 UUID 为真源，显示码可为 600519.XSHG，不能把六位代码设全局主键。
- instrument_aliases(instrument_id,provider,provider_symbol,valid_from,valid_to)，同 provider+symbol 的有效区间不可重叠。别名映射支持纠错与版本溯源。
- calendar_versions(id,market,timezone,source,hash)、calendar_sessions(calendar_version_id,trade_date,open_at,close_at,is_open)，唯一版本+日期；半日/分段交易以 session segments 扩展。
- universe_versions(id,workspace_id,definition,source,snapshot_id,hash)、universe_members(version_id,instrument_id,effective_from,effective_to,available_at)，按历史有效区间选成员，禁止拿当前列表推过去。
- instrument_status_events(id,instrument_id,event_type,effective_at,available_at,source,revision,snapshot_id) 包含停复牌、板块/ST/退市事件；rule_versions(id,market,scope,effective_from,effective_to,parameters,source,hash) 管交易单位、涨跌停、T+1、费用/税率与例外。具体数值由经核实的规则资料加载，不在应用全局硬编码。
- corporate_actions(id,instrument_id,type,effective_at,available_at,revision,payload,snapshot_id)，复权/现金/股本事件有不同用途；adjustment_versions(id,method,anchor_date,source,hash,snapshot_id) 固定复权基准和因子数据版本。
- fundamental_facts(id,instrument_id,metric,report_period,value,unit,published_at,available_at,ingested_at,revision,source_id,snapshot_id)，唯一来源+证券+指标+报告期+revision；修订追加，不覆盖。

PIT 查询必须指定 availability_policy：historical_reconstruction 按有证据的 available_at≤as_of 取当时修订；system_observed 再要求 ingested_at≤as_of。当前取得的“最新公告日期”不足以证明旧修订值历史可见；未知 available_at 不进入 strict。披露仅有日期而无时分时，以保守可交易时点策略处理并记录版本，不能假设当日开盘已可见。

## 数据管理与 Parquet

- data_sources(id,workspace_id,provider,capabilities,license_status,allowed_uses,credentials_ref,rate_policy,status)。license_status 未核实时不允许启用超出已确认用途的分发。
- sync_runs(id,task_id,source_id,requested_range,source_version,quality_status,snapshot_id)；quality_issues(id,sync_run_id,field,instrument_id,time_range,code,severity,details)。
- snapshots(id,workspace_id,kind,schema_version,manifest_uri,manifest_hash,source_id,created_at,status,coverage,availability_policy)。状态 staging→validated→published 或 rejected；只 published 可被新 dataset 引用。
- datasets(id,workspace_id,name,status)、dataset_versions(id,dataset_id,snapshot_ids,universe_version_id,calendar_version_id,adjustment_version_id,field_mapping,range,hash,restrictions)。固定 snapshot 列表，不能“latest”解析后不保存结果。
- field_definitions(id,key,type,unit,frequency,availability_semantics,source_mapping_version)。质量和单位字典与转换代码版本绑定。
- Parquet bars 字段：instrument_id、trade_date/bar_end_at、OHLC、volume_shares、turnover_amount、currency、price_basis、source_id、available_at、ingested_at、revision。分区/排序优化不是唯一性保证，发布前检查 id+bar_end+price_basis+source+revision 重复。
- manifest 列出对象 URI/hash、行数、schema、区间、源版本、单位、质量摘要。衍生特征、预测、净值/持仓/订单大表也采用不可变 Parquet，索引在 PostgreSQL；不把百万行时序全部存 JSON。

## 任务、事件与 artifacts

- tasks(id,workspace_id,type,owner_id,parent_id,run_id,status,attempt,priority,progress,created_at,started_at,ended_at,error_code,input_hash,idempotency_key)。唯一 workspace+owner+operation+idempotency_key；重复键不同 input_hash 返回冲突。
- task_attempts(task_id,attempt,worker_id,fencing_token,lease_until,heartbeat_at,status,error_code,usage_summary)，唯一 task+attempt；task_steps(task_id,attempt,step_key,status,started_at,ended_at,metrics)。
- task_events(task_id,seq,attempt,type,payload,created_at)，唯一 task+seq，seq 单调；终态以 tasks/成果事务为准。event payload 有 schema_version 并脱敏。
- outbox(id,event_type,aggregate_id,payload,published_at,retry_count)，消费者 event_receipts(consumer,event_id) 去重。
- schedules(id,workspace_id,job_type,config_version,timezone,calendar_id,trigger,misfire_policy,status)；schedule_occurrences(schedule_id,scheduled_for,task_id)，唯一前二者。
- artifacts(id,workspace_id,run_id,task_id,attempt,kind,uri,hash,size,schema_version,status,created_at)，只有通过校验的 committed 可被报告引用。引用 artifacts 遵循所属 run 权限，下载不能直接拼 URI。

## AI、证据与费用

- model_configs(id,workspace_id,provider,model,endpoint_ref,secret_ref,status)、model_config_versions(id,config_id,parameters,price_version,limits,hash)。供应商价格为配置版本，金额显示 currency，不能从未知价格估零。
- workflows/workflow_versions(id,workflow_id,engine,graph_schema_version,definition,prompt_versions,tool_allowlist,hash,status)；prompts/prompt_versions 维护文本与来源归属。
- analyses(id,workspace_id,owner_id,task_id,workflow_version_id,model_config_version_id,as_of,dataset_version_id,language,mode,status,manifest_id)。批量成员 analysis_items(parent_id,instrument_id,child_analysis_id,status)。
- evidence_items(id,workspace_id,snapshot_id,source_uri,source_hash,instrument_id,published_at,available_at,retrieved_at,value,unit,locator,license_scope)；允许 locator 指向原文片段或表格行列，不强制保留无权存储正文。
- analysis_claims(id,analysis_id,kind,text,structured_value,unit,validation_status)、claim_evidence(claim_id,evidence_id)。kind 为 fact/inference/risk/uncertainty。事实无证据不得成为有效 fact。
- budgets(id,workspace_id,subject_type,subject_id,period,currency,limit_amount,reserved,settled)、budget_reservations(id,task_id,call_id,amount,status)、model_calls(id,task_id,attempt,provider_request_id,config_version,input_tokens,output_tokens,cost,status,started_at)。原子比较 settled+reserved+requested≤limit；预留、结算、释放均幂等，未知费用保留 pending。

## 量化、选股、策略与报告

- factors/factor_versions(id,factor_id,expression,allowed_template,fields,frequency,hash)；factor_evaluations(id,task_id,factor_version_id,dataset_version_id,metrics_artifact_id)。
- experiments(id,workspace_id,task_id,dataset_version_id,factor_version_ids,model_template,split_spec,preprocess_spec,label_spec,seed,environment_hash,status)；quant_models(id,experiment_id,artifact_id,template_version,status)；predictions(id,task_id,model_id,dataset_version_id,range,artifact_id)。
- screens/screen_versions(id,screen_id,mode,definition,universe_version_id,missing_policy,score_formula_version,hash)；screen_runs(id,task_id,screen_version_id,dataset_version_id,as_of,result_artifact_id,restrictions)。
- strategies/strategy_versions(id,strategy_id,template_id,signal_ref,parameters,risk_limits,hash,status)；backtests(id,task_id,strategy_version_id,prediction_id,dataset_version_id,rule_version_ids,benchmark_id,start_date,end_date,mode,manifest_id,status)。backtest_results(backtest_id,metric_schema_version,metrics,curve_artifact_id,orders_artifact_id,positions_artifact_id,restrictions)。
- cost_model_versions(id,scope,effective_range,fee_components,currency,rounding,source,hash)、slippage_model_versions(id,template_id,parameters,price_basis,hash)，回测 manifest 固定引用；规则包将相应市场/日期映射到正确版本，不能用运行时“当前费用”覆盖历史。
- reports(id,workspace_id,source_run_type,source_run_id,version,language,as_of,content_artifact_id,manifest_id,status,restrictions)，唯一来源 run+language+version；report_evidence(report_id,evidence_id)。导出是 export_jobs(id,task_id,report_id,format,artifact_id)。
- watchlists(id,workspace_id,owner_id,name)、watchlist_items(watchlist_id,instrument_id,note)，唯一二者；列表成员改动不改变已经运行的股票池。

## 组合、模拟账本与资讯预警

- portfolios(id,workspace_id,name,base_currency)、portfolio_target_versions(id,portfolio_id,weights,as_of,source_run_id,hash)、portfolio_snapshots(id,portfolio_id,as_of,positions_artifact_id,valuation_snapshot_id)。
- rebalance_plans(id,task_id,portfolio_id,target_version_id,paper_account_id,as_of,orders_artifact_id,status)。确认后引用固定计划，不重新按最新权重生成。
- paper_accounts(id,workspace_id,currency,initial_balance,status,rule_version_id)、paper_orders(id,account_id,client_order_id,instrument_id,side,type,qty,limit_price,tif,status,rule_version_id,created_at)，唯一 account+client_order_id。
- paper_fills(id,order_id,execution_key,qty,price,fees,executed_at,source_bar_id)，execution_key 唯一；paper_position_lots(id,account_id,instrument_id,acquired_at,sellable_from,qty_remaining)。
- paper_ledger(id,account_id,event_key,fill_id,entry_type,currency,amount,qty,created_at)，event_key 唯一，append-only；paper_settlements(account_id,trade_date,rule_version_id,artifact_id)，唯一账户+结算日。余额/持仓更新与账本事务一致；现金冻结、部分成交及释放可追溯，不能简单覆盖余额。
- news_items(id,workspace_id,source_id,canonical_uri,hash,published_at,available_at,retrieved_at,title,content_ref,usage_scope)、news_instruments(news_id,instrument_id)、news_annotations(news_id,model_version,topic,sentiment,artifact_id)。
- alert_rules(id,workspace_id,owner_id,version,scope,condition,schedule,channels,status)、alerts(id,rule_id,rule_version,instrument_id,observed_at,source_ref,value,status,dedupe_key)，dedupe_key 唯一；notification_deliveries(id,alert_id/report_id,channel,dedupe_key,status,attempt,error_code)，渠道状态不修改研究 run 状态。

## 索引与保留

优先索引 workspace+created_at、task status+lease、instrument+available_at/report_period、来源/快照引用和外键。时序实体按真实查询用 Parquet 分区裁剪；不先分库。物理索引与分区需按数据量实验。

删除/归档规则：已引用版本保留；用户删除请求、授权撤回和到期数据按策略处理，记录失效原因和不可复现状态。备份清单与恢复校验见 06/12。

## DATA-02 发布前质量保护子项

D-024 复用 tasks 失败终态与错误字段，未新增表或迁移。校验失败不执行快照发布事务，snapshot_heads 保持上一有效版本。独立质量检查记录尚未实现。

## 007_quality（D-025）

sync_quality(task_id,attempt) 主键及外键关联 task_attempts；outcome 仅 succeeded/failed，code 为失败类别，snapshot_id 可空关联 snapshots，created_at 为服务器时间。记录与任务终态同事务，拒绝过期 Worker 的提交，不回填旧任务。通过 tasks 关联账号、工作区及数据源做读取授权。
