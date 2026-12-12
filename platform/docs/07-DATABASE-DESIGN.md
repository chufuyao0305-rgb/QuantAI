# 数据模型与存储设计

## 公共约定

以下是逻辑/约束设计，本轮不生成 migration。业务表主键 UUID；多 workspace 资源带 workspace_id，外键和唯一约束同时保护归属；服务层鉴权不可省略。时间戳 timestamptz/UTC，trade_date 和 report_period 为市场语义 date；金融金额/数量用 Decimal，币种/单位显式，特征可用浮点并记录 NaN 策略。所有时间范围采用明确边界，API 区间约定见 08。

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
