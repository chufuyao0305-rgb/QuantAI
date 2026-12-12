# 技术架构设计

## 基线与决策状态

保留任务书建议：React/TypeScript/Vite/Ant Design、Lightweight Charts/ECharts/i18next；FastAPI/SQLAlchemy/Alembic；PostgreSQL；Parquet/DuckDB；Redis/Celery。无未经确认的栈替换。Node Worker、Python 环境版本和部署规格为候选设计，不是已完成兼容性验证或已批准新增运维负担，见 13。

采用模块化单体应用服务与独立计算 Worker。前端经反向代理访问同源 API；API 只读写元数据、鉴权和提交任务。数据/AI/量化任务分别路由至独立队列和运行环境；业务状态统一落 PostgreSQL，Redis 仅作 broker、缓存、短期协调，不作为成果或任务真源。

## 建议目录（实施阶段创建，本轮不创建实现）

platform 下规划 frontend、backend、workers、contracts、deploy、tests、docs。backend 按 03 领域分模块，每模块含 API schema、应用服务、领域规则和仓储接口。workers 下区分 data、quant、AI adapters；contracts 管理 JSON schema 与版本，不能依赖某引擎内部类。

references 不是运行依赖目录；实施时从固定版本构建合法可用的包或镜像，记录依赖与归属，不把开发机绝对路径写入配置。

## 服务与部署

- 反向代理：TLS、静态文件、请求大小、SSE 超时与访问日志。API 不公开内部 Worker 端口。
- API：FastAPI、SQLAlchemy、Alembic，模块化单体；数据库连接池与查询超时可配置。
- PostgreSQL：元数据、任务/outbox、权限、预算账本、版本与 artifact 索引。migration 需备份、前后兼容与恢复计划。
- Redis：Celery broker、缓存、限流协调。逻辑命名空间/凭据隔离；重启后由数据库协调任务状态。
- Python Worker：数据同步和 Qlib 分环境；CN 按授权与依赖结果隔离，不能把全部参考 requirements 合并。
- 可选 Node Worker：TradingAgents 当前 TS 基线需要独立执行；由 Python AI bridge 通过内部 HTTP/JSONL 适配，二者择一经实验确认，不自行宣称 Node 直接运行 Celery。
- ArtifactStore：初期使用配置化受控本地/共享文件存储，临时写入校验后发布，数据库记录 URI/hash/权限；未来可增加 S3 兼容后端，不引入首期强依赖。

建议验证环境为 Linux 容器或 WSL2，Windows 本机作为开发入口；Qlib/Cython/LightGBM 与 Node 安装兼容性需实验。容器编排可先采用 Compose，Kubernetes 不是首期前提。部署方案保持可替换，不能在本轮安装或启动。

## 任务可靠性

数据库事务创建 run/task/outbox，dispatcher 发布 Celery。Celery 按至少一次投递设计，不能承诺 exactly-once。Worker 按 task_id+attempt 获取租约和递增 fencing_token，提交时校验当前 attempt/token；重复投递只读已有状态。心跳超时触发 lost 处理，只有协调器能新建 attempt。

产物先写 attempt 专属临时路径→校验 schema/hash→持久化 artifact→事务登记引用与终态→完成事件 outbox。失败或过期 Worker 的临时对象异步清理，不得覆盖当前成功结果。取消信号协作传播，进程失控达到超时则终止隔离进程并记录取消原因，不强行中断数据库提交。

调度唯一键 schedule_id+scheduled_for；只有一个有效调度器租约。业务阶段事件持久化，SSE 按 seq 重放，Redis pub/sub 可作低延迟提示，不作为唯一事件源。批量 parent 汇总 child，子任务终态不重复计数。

## 数据与可复现性

Parquet 按市场/频率/日期等分区，manifest 固定文件列表/hash、schema、来源、单位、时间和质量。禁止“同一路径覆盖后仍用旧版本 ID”。DuckDB 查询固定 manifest，按 workspace 及字段/来源权限限制，不暴露任意 SQL 或文件路径。

训练/回测 manifest 绑定 dataset/universe、披露/可得时点策略、日历/复权/市场规则、引擎代码、环境锁/镜像 hash、种子、参数、运行模式及限制。研究重跑创建新 run。特征版本与成交原始价格口径分开，不能混用生成收益。

## 安全与预算

单部署采用服务端会话、HttpOnly/Secure/SameSite Cookie，同源前端；变更请求校验 CSRF token 与 Origin，密码安全散列、会话撤销/过期和登录限流。将来 OIDC 属可选扩展。每次请求验证 workspace membership 与资源归属，artifact 下载再次鉴权。

密钥只存加密值或外部 secret_ref，主密钥不入库/日志/前端；Worker 仅获取所需权限。模型端点与数据 URL 管理员白名单，防 SSRF；无用户任意 shell、Python 路径、未信任 pickle 或可执行 YAML。Qlib 动态实例化只允许预登记模板；模型 artifacts 校验来源和 hash 后在隔离环境读取。

外部资讯/文档按不可信内容放证据区，不能覆盖系统指令、扩大工具权限或读取密钥。工具白名单、出网域名/超时/数据量上限由平台执行，不能依靠提示词自律。

调用前在数据库原子预留最大可计费用，限模型 token、轮次、并发和工具次数；调用后结算 usage。重试另记 call_id/attempt 和费用，失败调用有未知费用时保留预留待对账。硬上限依赖供应商计费颗粒，平台在每次调用前防超额，不能保证已经发出的外部调用立即停止计费。

## 备份、可观察性与容量

日志关联 request_id/task_id/run_id/attempt；指标包括排队、步骤耗时、错误码、缺失率、Worker 心跳、事件积压和预算。结构化日志做密钥与敏感文本脱敏，详细来源内容依权限查看。

备份覆盖 PostgreSQL、artifact manifests/对象、配置版本与可恢复的 secret 管理材料；采用一致性时间点与 hash 清单。恢复先在隔离环境核验引用完整性，再维护窗口切换。建议验证目标 RPO 24h、RTO 4h，取决于硬件/数据规模，不作为已测承诺；保留策略须符合数据授权及研究复现要求，删除引用数据前标记受影响运行。

容量假设：首个实验环境 8 CPU/32GB RAM、SSD，10 个活跃用户、2 个重计算并发、5 个轻量 AI/数据并发；用于建立基线，不是采购建议或承诺容量。元数据接口在该基线离线样例下 p95≤1s、提交≤2s、事件正常传播≤3s为待测目标；不把供应商延迟计入本地接口目标，另显示端到端耗时。目标不满足时先测瓶颈再调整方案。
