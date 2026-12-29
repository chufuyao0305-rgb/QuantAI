# 菜单与页面设计

## 公共规则

所有下述后端接口均以 `/api/v1` 为前缀，准确契约见 08。列表支持权限过滤、分页/排序、时间范围、URL 查询条件与导出权限检查。任何运行按钮进入参数确认视图，显示数据版本、成本上限和校验结果，再提交任务；浏览详情不隐式调用付费 API。

业务资源详情统一显示状态、版本、数据截止时间、来源、创建人和关联任务。证券跳转统一 `/stocks/:instrumentId`；运行跳转 `/tasks/:taskId`；报告跳转 `/reports/:reportId`。空数据、无权限、未配置、同步失败、数据过期、历史数据不足分别展示，不能都显示空列表。

一级菜单与二级菜单如下；每项写明页面、操作、数据/接口及业务跳转，覆盖后续规划而非声明全部首期上线。

## 01 综合工作台 `/dashboard`

- 概览：自选涨跌、数据健康、最新研究、任务、用量/预算、风险摘要。操作为切换 workspace/as_of、自选组、刷新已有摘要。数据来自证券、任务、报告、质量、预算聚合；GET `/dashboard`。卡片跳对应列表，证券跳统一详情。
- 最近研究：按 AI/量化/回测筛选，展示名称、版本、状态、完成时间和限制；GET `/research-activity`；操作打开报告、任务或按旧参数复制新运行，不能覆盖历史。

## 02 市场行情 `/market`

- 行情列表 `/market/quotes`：代码/名称/市场、价格、涨跌、成交量额、来源、延迟。搜索、排序、加入自选；GET `/instruments`、`/quotes`，数据来源为已启用 Provider 的标准化快照，不由浏览器直连供应商。
- 自选股 `/market/watchlists`：分组、标的、备注、最近研究；GET/POST `/watchlists`，PUT/DELETE `/watchlists/{id}/items/{instrument_id}`。点击进入详情，批量分析带入当前组的固定标的清单。
- 股票详情 `/stocks/:instrumentId`：见文末统一详情规范，所有证券模块复用。
- 当前实现（D-058）：行情列表由主要指数、市场广度、行业板块、排行榜与服务端排序的报价表组成；自选页按分组展示跟踪统计、涨跌、资金流与备注；个股详情为报价头部加行情、财务、资金与两融、量化信号、资讯与风险、AI 研究六页签。数据来自 `/market/*` 接口，旧自选页中的冻结快照历史移至 `/data/snapshots`。

## 03 智能选股 `/screening`

- 条件选股 `/screening/rules`：编辑股票池、行业/价格/财务/因子条件、缺失处理、as_of，预览字段口径；GET/POST `/screens`、POST `/screens/{id}/runs`。数据来自 snapshot、factor/prediction；结果冻结条件版本。
- 联合选股 `/screening/joint`：选择定量信号、AI 工作流、候选上限和标签映射，显示预算；同 runs 接口通过 mode 区分。可从结果保留原排序创建新 screen 版本，不直接改已完成结果。
- 结果详情 `/screening/runs/:id`：候选/排除/未评估分栏，量化分数、AI 标签、引用、理由；GET `/screen-runs/{id}`。转自选走 watchlist 接口，转策略走策略草稿接口；点击报告或股票保持时点。

## 04 AI 投研中心 `/ai-research`

- 新建分析 `/ai-research/new`：单股/批量、分析时点、工作流、模型、语言、预算；GET `/workflows`、`/model-configs`，POST `/analyses/precheck`、`/analyses`。展示预检缺口与估算，不直接接受 LLM 自造数字。
- 运行记录 `/ai-research/runs`：按证券/工作流/状态筛选，GET `/analyses`；运行详情 GET `/analyses/{id}`，含步骤、usage、证据和关联任务，成功跳报告，失败进入诊断/复制重试。
- 工作流模板 `/ai-research/workflows`：只读研究者选择已发布模板；管理员在 AI 管理编辑版本。GET `/workflows`，打开版本节点/输入输出/限制。

## 05 量化研究中心 `/quant`

- 数据集 `/quant/datasets`：快照、股票池、字段、区间、可用时点/质量；GET/POST `/datasets`，GET `/datasets/{id}`。通过数据中心生成新快照，不原地修改数据集版本。
- 因子研究 `/quant/factors`：定义、表达式白名单、频率、缺失率、IC/相关性、行业分层；GET/POST `/factors`、POST `/factors/{id}/evaluations`、GET `/factor-evaluations/{id}`。结果关联 dataset、因子版本与任务。
- 实验 `/quant/experiments`：配置 Alpha/模型模板、标签、train/valid/test/隔离窗、种子；GET/POST `/experiments`、GET `/experiments/{id}`。提交后查看训练事件与样本外指标，数据来源 Qlib artifacts。
- 模型与预测 `/quant/models`：模型版本、训练区间、评价与可用状态；GET `/quant-models`、POST `/quant-models/{id}/predictions`、GET `/predictions/{id}`。预测结果可送选股/策略。

## 06 策略中心 `/strategies`

- 策略库：名称、模板、信号、版本、最近回测、风险约束；GET/POST `/strategies`。复制、归档、从选股/预测创建草稿；列表进入 `/strategies/:id`。
- 策略详情/版本：参数 schema 表单、信号依赖、调仓规则、变更说明；POST `/strategies/{id}/versions`、GET `/strategies/{id}`。已发布版本只读，新版本不会改变旧回测；“回测”带版本跳回测配置。

## 07 回测中心 `/backtests`

- 新建回测 `/backtests/new`：strategy_version、dataset、universe、信号、区间、基准、现金、费用/滑点/规则及 strict/exploratory；POST `/backtests/precheck`、POST `/backtests`。预检报告定位缺口来源。
- 记录与详情 `/backtests/:id`：GET `/backtests`、`/backtests/{id}`、`/backtests/{id}/orders`、`/backtests/{id}/positions`。展示净值/回撤/基准、费用、成交率、拒单、版本和限制；订单可跳证券与规则说明。
- 回测对比 `/backtests/compare`：选同口径结果，GET `/backtest-comparisons?ids=...`；展示区间/基准/数据/规则差异，对不同模式标记不可直接比较。复现 POST `/backtests/{id}/reproductions`，返回新任务。

## 08 投资组合 `/portfolios`

- 组合列表与详情 `/portfolios/:id`：目标权重、持仓快照、净值/暴露/回撤、来源；GET/POST `/portfolios`、GET `/portfolios/{id}`，PUT `/portfolios/{id}/targets`。保存目标不改模拟账户。
- 再平衡 `/portfolios/:id/rebalance`：当前与目标差异、现金和约束，POST `/portfolios/{id}/rebalance-plans`、GET `/rebalance-plans/{id}`；用户确认后创建模拟委托，或仅保存研究报告。

## 09 模拟交易 `/paper`

- 虚拟账户 `/paper/accounts/:id`：现金/权益、可卖量、持仓批次、结算日；GET/POST `/paper-accounts`、GET `/paper-accounts/{id}`。初始化虚拟资金需明确金额，重置建立新账户不抹历史。
- 委托与成交 `/paper/orders`：证券、买卖、数量、类型、有效期、状态/拒单原因；GET/POST `/paper-orders`、POST `/paper-orders/{id}/cancel`，GET `/paper-fills`。以版本规则撮合，不提供真实券商入口。
- 结算与账本 `/paper/ledger`：GET `/paper-accounts/{id}/ledger`，按交易/费用/公司行动回溯；可从成交进入股票详情和相关研究。

## 10 资讯与舆情 `/news`

- 资讯流：标题/来源、发布时间/抓取时间、关联证券、重复组与内容使用限制；GET `/news`、GET `/news/{id}`。按来源/证券/时间筛选、打开合规原链接或摘要；原文无权留存时不展示全文。
- 主题与情绪 `/news/topics`：主题聚合、情绪模型版本/样本数/覆盖；GET `/news-topics`。点击查看贡献文章和证券，转 AI 分析时先冻结证据包，不能将当下资讯注入历史研究。

## 11 监控预警 `/alerts`

- 规则：价格、数据质量、任务、策略或组合风险阈值、日历、静默窗口、渠道；GET/POST `/alert-rules`、PATCH `/alert-rules/{id}`。启用前展示可读取数据范围和测试结果。
- 触发历史：GET `/alerts`、PATCH `/alerts/{id}` 确认已读；详情含触发值/阈值/时点/来源及通知结果。POST `/alert-rules/{id}/tests` 仅模拟评估、不默认外发。

## 12 研究报告 `/reports`

- 报告库：类型、证券、as_of、生成版本、来源运行、限制；GET `/reports`。检索、筛选、授权范围内阅读，点击 `/reports/:id`。
- 报告详情：GET `/reports/{id}`、GET `/reports/{id}/evidence`；事实/推断/风险/缺失分区，数值点击溯源；POST `/reports/{id}/exports` 后走受控 artifact 下载。生成新版本创建新 report_id，不改旧正文。

## 13 AI 管理 `/ai-admin`

- 模型供应商与配置：供应商地址白名单、模型名、超时、采样、上下文与最大 token；GET/POST `/model-configs`、PATCH `/model-configs/{id}`，POST `/secrets` 存凭据。配置测试 POST `/model-configs/{id}/tests` 需展示可能费用并显式执行；本阶段不调用。
- 工作流/提示词：GET/POST `/workflows`、POST `/workflows/{id}/versions`；节点能力、输入输出、工具白名单、费用上限，发布新不可变版本。执行中任务固定旧版本。
- 用量与预算：GET `/usage`、GET/PUT `/budgets`；按模型/用户/任务展示已用/预留/可用，支持禁止新调用与并发限额；不把 token 估计显示成已结算账单。

## 14 数据中心 `/data`

- 数据源：GET/POST `/data-sources`、PATCH `/data-sources/{id}`；能力、状态、授权用途、限流、凭据引用，数据源测试 POST `/data-sources/{id}/tests` 由管理员显式执行。
- 同步与覆盖：POST `/data-syncs`、GET `/data-syncs`、GET `/data-quality`；源表/字段、交易区间、单位、异常/缺口、任务与最后成功时间；失败定位到任务日志，不覆盖旧版本。
- 快照与字典：GET `/snapshots`、GET `/snapshots/{id}`、GET `/data-dictionary`；manifest、hash、质量与可得时间；选择快照创建 dataset，历史引用只读。

## 15 任务中心 `/tasks`

- 任务列表：GET `/tasks`；类型、状态、优先级、创建人、queued/running 时长、预算、父批次。取消 POST `/tasks/{id}/cancel`，重试 POST `/tasks/{id}/retries`；权限与可操作状态由服务端决定。
- 任务详情 `/tasks/:id`：GET `/tasks/{id}`、GET `/tasks/{id}/events`（SSE）、GET `/tasks/{id}/logs`；步骤/attempt/事件序列、输入版本、产物、失败码和用量；断线重连按事件序号补齐。
- 调度计划 `/tasks/schedules`：GET/POST `/schedules`、PATCH `/schedules/{id}`；类型、时区、日历、触发时间、missed 策略、启停、最近实例。删除/禁用不自动取消已开始任务。

## 16 系统管理 `/settings`

- 成员与角色：GET `/members`、POST `/members`、PATCH `/members/{id}`、GET `/roles`；显示 workspace 范围、有效权限，禁止越权提升；邀请能力实现前不能假装已发邮件。
- 偏好：GET/PATCH `/preferences`；语言、显示时区、主题、默认市场/日期，当前页面切换文案不重跑研究。
- 审计与健康：GET `/audit-events`、GET `/health/details`；配置、导出、运行、权限等变更可查，管理员诊断不显示凭据。
- 备份恢复：POST `/backups`、GET `/backups`、POST `/backups/{id}/restore-plans`、POST `/restore-plans/{id}/executions`；先检查一致性与恢复计划，执行需管理员显式确认并进入维护窗口，不自动覆盖运行中数据库。

## 统一股票详情页字段与联动

头部：名称、标准代码、交易所、币种、上市/退市状态、自选、研究按钮；固定 instrument_id，不能仅以 name 或六位代码查关联。

- 行情 tab：OHLCV、成交额、复权方式/基准、来源与截止，GET `/instruments/{id}`、`/instruments/{id}/bars`、`/instruments/{id}/events`。切复权只改展示数据，图表与指标口径同步。
- 财务 tab：指标/单位、报告期、披露/可得时点、修订版本和缺失状态；GET `/instruments/{id}/fundamentals`，选择 as_of 后只用当时可见版本。
- AI tab：已生成报告摘要、工作流/模型、证据/限制；GET `/analyses?instrument_id=...`。新分析跳配置而非自动执行。
- 量化 tab：信号/因子时间序列、模型版本、样本段；GET `/instruments/{id}/signals`，点击实验和预测详情。
- 资讯/风险 tab：GET `/news?instrument_id=...`、`/alerts?instrument_id=...`；历史时点默认过滤；风险不足注明覆盖情况。
- 持仓与历史研究 tab：GET `/instruments/{id}/research-links` 聚合授权组合/回测/报告链接；无权资源不泄露存在性。

所有 tab 固定同一 as_of，上下文修改后作废尚未提交的预检。页面数据完整度与授权只影响相关能力，不用“全部正常”掩盖局部缺失。
