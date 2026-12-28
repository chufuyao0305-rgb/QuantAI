# M1/M2 工作区与合成研究（本机个人评估）

M4-C新增合成资讯、规则预警及独立站内投递，031迁移与证据见[M4-C结算](../docs/M4-C-CLOSEOUT.md)。启用前停写备份并verify后再迁移，本轮不改常驻库。仅导入固定合成样本，创建绑定模拟账户的规则后手动评估；投递失败只重试站内通知，最多三代。历史查询按可得时间，静默/已读/确认不交易；无AI情绪或外部通知渠道。D-049起可手动导入巨潮公告、东方财富个股新闻、财联社电报和华尔街见闻快讯（单次最多50条、不重试），只存标题/摘要/原文链接，按中文固定字典打标签，标注个人自用、未授权。

M4-B新增组合/不可变目标权重/再平衡建议/显式确认模拟委托与030迁移，验收状态见[M4-B结算](../docs/M4-B-CLOSEOUT.md)。先停写备份并verify后再升级，本轮不改常驻库。建议不会改变账户，确认只创建模拟委托，仍需手动推进会话。研究草稿跨数据集须确认，研究日期晚于模拟日期禁止执行；默认晚期预测可能不适配现有样本窗口。无真实券商/资金或M4-C功能。

M4-A新增模拟账户底座与029迁移，状态见[M4-A结算](../docs/M4-A-CLOSEOUT.md)。使用前先按既有流程停写/备份/verify，再执行alembic upgrade head；本轮不改常驻库。正式页先保存模拟规则，再创建虚拟账户、确认限价委托并手动推进下一会话。所有资金为虚拟数额，行情为冻结SYNTH，规则/费用/触价是演示假设，无券商连接；M3-C草稿不会自动下单。公司行动、税务、真实撮合和strict仍不支持。

M3-C已增加正式联合选股页面与028迁移，本机合成范围验收通过，证据见[结算](../docs/M3-C-CLOSEOUT.md)。使用前按既有流程停写、备份并verify后再执行alembic upgrade head；本轮不替用户升级常驻库。需要既有M0固定TradingAgents构建和隔离Qlib环境。先创建合成数据集/训练登记预测、离线模型配置、零价预算及标签映射，预检后提交；结果可导出并保存不可执行策略草稿。所有AI标签明确是固定离线响应契约样例。

从 platform 目录使用 PowerShell 7、Python 3.12、Node 22 和 Docker。已安装前端依赖的工作区可跳过 npm --prefix frontend ci。

```powershell
python -m venv .tmp/m1
.tmp/m1/Scripts/python -m pip install -r backend/requirements.lock
npm --prefix frontend ci
pwsh -File backend/check.ps1
```

验收脚本使用本机 postgres:16 和 redis:7-alpine，随机数据库口令和随机回环端口，临时库 qa_test。仅在新容器上执行升级、降级、升级、pytest 与 Playwright，结束时停止并自动移除。加 -ApiOnly 可单独验证后端，仍会启动 Celery 进程测试崩溃与恢复。浏览器测试使用 Chromium，端口 5191 和 8191 需空闲。独立执行测试文件时不要指向业务库或共享 Redis。

## 本地持久运行

准备专用 PostgreSQL 16 空库，使用当前进程环境变量 QUANTAI_DATABASE_URL 提供 SQLAlchemy 连接串（postgresql+psycopg 驱动）。凭据勿存入前端或版本库。以下命令从 platform 执行，初始化账号仅首次执行，交互输入密码。

```powershell
$env:QUANTAI_ORIGIN = 'https://127.0.0.1:5173'
.tmp/m1/Scripts/python -m alembic -c backend/alembic.ini upgrade head
.tmp/m1/Scripts/python backend/bootstrap.py personal "个人研究"
.tmp/m1/Scripts/python -m uvicorn app:app --app-dir backend --port 8191 --no-proxy-headers
```

另一 PowerShell 7.4+ 终端在 platform 先执行 `. ./backend/dev-https.ps1` 生成仅供本地开发的临时自签证书，再执行 npm --prefix frontend run dev，Chromium 打开 https://127.0.0.1:5173/ 。正式工作区为首页，P0 原型入口为 /prototype.html#/dashboard，/workspace.html 保留兼容。自签证书不会写入系统信任库，浏览器会显示证书提示。回环地址仅用于本地开发，其他部署需要 HTTPS 和同源 /api/v1 代理。当前限流按账号及直连地址统计，共用代理地址会合并计数。

## 个人自选

已有 005 数据库先备份，再按上述命令升级到 006_watchlists。降级到 005 会删除自选分组和备注。管理员登录 workspace.html，在「我的自选股」创建分组，从当前有效的快照中选择证券并加入。支持编辑备注、确认移除和查看对应日期的日线。组名在个人工作区内唯一。若提示版本冲突，请先刷新自选、核对新备注再修改。展示的价格为样本最后一日收盘价。

## 运行工作区登录统计与本地快照

已有身份库先备份、停止旧后台进程，再升级到 006_watchlists。迁移需要 PostgreSQL 可用的 btree_gist 扩展及创建权限，亦可由数据库管理员预装。降级至 004 会移除证券和日历关联。有同步任务时禁止直接降级至 003，需恢复迁移前备份。降级至 002 会丢失批次关系并把取消状态转为失败，继续降级至 001 会删除任务历史。为后台两个进程设置同一个 QUANTAI_DATABASE_URL 和专用 QUANTAI_BROKER_URL（Redis 连接串）。在 platform/backend 下分别启动两个终端。

```powershell
../.tmp/m1/Scripts/python worker.py
```

```powershell
../.tmp/m1/Scripts/python -m celery -A worker:queue worker -Q quantai-io --pool=solo --concurrency=1 --without-gossip --without-mingle --hostname qa-io-manual@localhost
../.tmp/m1/Scripts/python -m celery -A worker:queue worker -Q quantai-ai --pool=solo --concurrency=1 --without-gossip --without-mingle --hostname qa-ai-manual@localhost
../.tmp/m1/Scripts/python -m celery -A worker:queue worker -Q quantai-compute --pool=solo --concurrency=1 --without-gossip --without-mingle --hostname qa-compute-manual@localhost
```

三个 Worker 进程分别消费 IO、AI、计算队列，单个长任务不会阻塞其他类别。

第一个进程负责投递与租约回收，第二个进程负责执行。管理员在工作区选择周期并生成统计。若任务停在排队中，检查两个进程、Redis 地址与 outbox.retry_count。中断后重新启动即可处理积压任务。独立 Worker 使用本机测试过的 solo 模式，尚未做多机部署验证。

选择全部周期会生成三个独立任务。排队或执行时可逐项取消，已完成的统计保留。刷新或断线不会取消任务。使用其他反向代理时请关闭 /api/v1/tasks/{id}/events 的响应缓冲，读超时应大于 10 秒心跳间隔。验收脚本会为浏览器账号延后投递一个排队任务，以便稳定复测刷新、取消确认与事件重放。

## 导入本地样本

导入完成后，点击工作区的「历史行情与股票详情」。在顶部搜索本地或供应商代码，选择来源与快照版本。可切换不复权和等比后复权、设置起止日期、展开来源核对散列。列表仅含最近 50 个快照中已关联证券并通过校验的版本。合成样本的两种价格相同；智兔查看仍需下述本机工作区绑定。无需新增迁移。

升级后在原工作区重新导入已有样本即可补建证券和日历关联。展开快照的「证券映射与交易日历」查看供应商代码、映射覆盖期、版本及市场本地时段。合成日历仅供测试，智兔仅显示实际观测日期。

管理员在工作区选择合成样本并点击导入快照。默认文件目录为 platform/.tmp/m1-artifacts，长期运行时请在 API 和 Worker 进程设置相同的 QUANTAI_ARTIFACT_ROOT 绝对路径，放在静态站点外，与数据库一并备份。验收脚本使用独立临时目录。下载通过 API 重新鉴权及校验。

智兔仅限已获授权的个人工作区。在 API 进程指定 QUANTAI_ZHITU_WORKSPACE 为该工作区 UUID 并重启，可从 /api/v1/auth/me 获取 ID。仅支持本机 D-012 记录的固定样本目录与清单摘要。没有该样本时使用合成路径即可。移除绑定并重启 API 会停止接受新导入及快照读取，已排队任务仍可执行，历史任务元数据保留。两类样本均禁用回测。此功能不会联网抓取。

### 同步质量记录

升级至 007_quality 后，新同步任务的成功或失败结果随终态事务记录。工作区“同步质量记录”点击刷新查询，显示任务、执行次数、错误分类与成功快照 ID。仅本人及当前工作区可见，智兔授权每次查询复核。旧任务不回填，取消不算质量失败，错误分类不提供具体行列。

## 固定本机服务（2026-12-13）

已创建 quantai-postgres（127.0.0.1:15432，数据库 quantai，用户 postgres）及 quantai-redis（127.0.0.1:16379，DB 0）。使用独立命名数据卷及 unless-stopped，不影响已有 secureops-pg。密码在 Git 忽略的 services.env.local、redis.conf.local、connections.local 中；不要提交这些文件。

从仓库根目录启动：`docker compose -f platform/backend/compose.yaml up -d`。停止可用 `docker compose -f platform/backend/compose.yaml stop`，保留数据卷。

每个 API、Worker、协调器终端先执行 `. ./platform/backend/local-env.ps1`（仓库根目录）；在 platform 下改为 `. ./backend/local-env.ps1`，再按上文启动相应进程。连接串已对特殊字符编码。当前新库已升级 007_quality，尚未创建登录管理员。验收仍用 check.ps1 独立临时库，不指向此库。

### 质量规则与字段诊断

已有库备份后升级至 009_quality_diagnostics（含 008_quality_rules）。新结果记录 local-bars-v2；旧结果版本保持未知，不回填。失败诊断仅记录从 1 开始的样本行号和相关字段名，不保存原始值。价格或量价关系错误列出参与校验的字段组；缺字段列出缺失字段，空表及来源错误没有行号。仍为首个失败的定位，不是全表错误清单。降级至 007 会丢失诊断与规则版本。常驻业务库不会由验收脚本升级。

### 质量历史分页

质量页面每页 20 条，可筛选成功或失败、前后翻页；刷新回到第一页，切换工作区重置查询。API 另支持 source=fixture/zhitu，limit 为 1—50，next_cursor 原样 URL 编码后作为 cursor 传回。每页重新鉴权；新增结果需刷新查看，无总数和任意页跳转。本批无新增数据库迁移。

### 质量报告详情与导出

质量历史中点击“质量报告详情”，可查看规则版本、任务与执行次数、记录时间、来源、结果和首个失败诊断。点击“导出质量 JSON”下载该次执行的脱敏元数据报告；下载时重新验证会话、当前工作区、本人和样本权限，并写入审计。没有数据原值、凭据或文件路径。成功仅表示既有本地样本校验通过，不代表全量质量或回测适用性。本批无需数据库迁移。

### 工作区审计

已有库备份后升级到 010_audit_read，为管理员增加 audit.read 权限及工作区历史索引。登录后在“工作区审计”查看操作标识、操作者 ID、请求 ID 和时间；可按登录或质量报告下载筛选，每页 20 条。刷新返回第一页。只读和研究员没有此权限。列表仅当前工作区，不包括没有关联工作区的登录失败事件；不提供全局安全审计、删除或导出。降级撤回查询权限和索引，不删除审计记录。

### 退出所有设备

登录后点击“退出所有设备”，确认后撤销此账号全部现有会话（跨工作区），当前页面回到登录。其他设备下次请求返回 401；不影响其他账号，不取消后台任务。请求要求 Origin 和 CSRF。此功能无需迁移，不提供主动跨标签广播。

### 同浏览器标签页同步

正式工作区登录、切换工作区、退出及全部退出成功后，写入无身份信息的随机通知标记。同源其他标签页收到 storage 事件后重新加载，由服务端重新鉴权。未保存令牌或工作区身份；关闭浏览器存储时无法广播，仍由下一次 API 请求检查。不同浏览器或其他设备不接收该通知；后台标签页可能延后处理。不取消后台任务。

会话专项验收：`pwsh -File backend/check.ps1 -BrowserPattern all-session`。仍运行迁移、全部后端测试及 Redis 故障验证，仅筛选浏览器用例；不等同完整工作区浏览器回归。

## 成员角色管理与恢复演练

已有库备份后升级到 011_members_manage，管理员可在成员列表调整已有成员角色。最后一位有效管理员不能降级，角色冲突需刷新；每次写入重新鉴权并审计。不提供新增账号、邀请或移除成员；调整不会修改密码。

check.ps1 现在在 Worker 尚未启动时准备专用合成快照，使用 pg_dump/pg_restore 将 qa_test 恢复到同一隔离容器中的 qa_restore，逐表比较，再复制演练目录并校验文件散列。只接受 qa_test 及 m1-check-* 目录；临时容器销毁时恢复库一并删除。此证据仅覆盖本机静止测试检查点，不代表生产一致性备份、加密离机保管或切换应用后恢复已验收。

## 012—013：成员访问与本地数据源配置

已有库先做备份，停止旧进程后升级到 013_source_settings。管理员可输入已有本地账号将其加入当前工作区（默认只读），确认后移除；不发送邮件、不创建或重置他人密码。移除采用停用成员关系，已有会话立即无法访问该工作区；重新加入时撤销其旧工作区会话，防止旧会话复活。成员自己的其他工作区保留。仍保护最后有效管理员。降级 012 会删除停用成员关系及其会话。

“数据源配置”仅支持 fixture 和获授权 zhitu 本地样本。启停按工作区保存，配置版本冲突需刷新；停用阻止新同步，不取消已排队任务、不撤销历史读取权限。智兔的实际读取授权仍由本机工作区绑定独立控制。无联网抓取、凭据编辑或新增供应商。

恢复演练现包含应用切换到 qa_restore 和复制后的文件目录后，实际登录、下载 Parquet 和读取日线；只覆盖静止本机检查点，不代表生产切流及 RPO/RTO 验收。

## 本机离线备份工具（2026-12-14）

从 platform 执行。先停止 API、Celery Worker 和协调器，确认没有其他写库或写文件的客户端；工具不会自动停止进程，--writers-stopped 是操作员确认，不是自动一致性证明。备份目录必须是全新目录，不能放在 artifact root 内。

```powershell
.tmp/m1/Scripts/python backend/backup.py create .tmp/backups/checkpoint-20261214 --container quantai-postgres --database quantai --artifacts .tmp/m1-artifacts --writers-stopped
.tmp/m1/Scripts/python backend/backup.py verify .tmp/backups/checkpoint-20261214
```

产物含 database.dump、artifacts/ 和 backup-manifest.json，清单记录大小与 SHA-256。只有 verify 成功才可使用；失败留下目录供检查，重试应选择新目录，不覆盖。目录扫描拒绝文件链接/junction，文件在备份期间改变则拒绝完成。散列校验不是签名或加密，备份含账号密码散列和业务数据，应保存在受控本地目录，不提交版本库。

恢复时先 verify。仅恢复到新建空库与新文件目录，保留原库及原文件；使用 docker cp 将 database.dump 复制入选定 PostgreSQL 容器，再 createdb 新库、pg_restore --exit-on-error 导入。把 artifacts 复制到新目录，分别配置新的 QUANTAI_DATABASE_URL 与 QUANTAI_ARTIFACT_ROOT，再启动 API 做登录/快照/下载/日线检查。Worker/协调器保持停止，直到确认任务及独立 Redis 队列的恢复策略；不要将恢复库直接接回原有积压队列。确认后再由操作员决定切换，工具不会覆盖常驻库或自动切流。

check.ps1 已用上述备份工具生成专用合成快照检查点，再恢复到临时 qa_restore，用包内文件副本完成实际应用读取；不是生产 RPO/RTO 或在线一致性证明。当前不含离机加密、轮换删除和自动调度。

## 智兔手动历史日线

已有库备份后升级到 039_zhitu_history 或更新版本。API 与 Worker 使用相同的 `QUANTAI_ZHITU_WORKSPACE`，Worker 通过服务端环境读取 `ZHITU_API_TOKEN`。管理员在「数据中心 → 数据源配置」启用智兔，选择或输入沪深股票代码，填写起止日期并提交。每次同步一只股票，最多覆盖 366 个自然日，截止日期最晚为上海时区的昨天。同步结果可在任务中心和数据快照查看。

每次任务最多请求两次，分别读取不复权和比例后复权日线。两套记录通过日期、成交量和成交额校验后，按股票发布为指定区间的新快照。旧快照保留，可按版本查看。同一幂等键与同一请求复用任务。失败保留该股票的当前快照，后台恢复时不会重新向智兔请求。快照仅供个人查看，成交量单位按样本推断，回测仍禁用。

凭据回显拦截后，原始列表响应保存在.gitignore覆盖的.tmp/zhitu-online-captures/，可设QUANTAI_ONLINE_CAPTURE_ROOT；该目录应与前端静态服务隔离并受控保管。清单引用原始SHA及采集时间。原始捕获目录不属于现有artifact备份包，需单独纳入保管方案。

普通 `check.ps1` 不访问供应商。显式设置 `QUANTAI_ZHITU_YEAR_CHECK=1` 后，`test_snapshots.py` 会在测试库通过手动同步入口验证平安银行和贵州茅台的 2025 年日线，各请求两次。测试从进程环境或本地 `.env.local` 读取证书。

## 服务启动预检与健康检查

API与Worker在创建连接前验证服务配置：PostgreSQL psycopg连接串、HTTPS Origin及合法端口、Redis/rediss地址，以及artifact目录不能位于src/public/dist静态目录。配置错误只报告INVALID_SERVICE_CONFIGURATION，不回显连接串。服务配置必须包括QUANTAI_DATABASE_URL、QUANTAI_BROKER_URL、QUANTAI_ORIGIN。

启动前从platform运行`.tmp/m1/Scripts/python backend/operations.py --dependencies-only`。输出仅包含database/schema/broker/artifacts布尔项，全部通过退出0，否则退出1。artifact目录需预先由操作员创建；检查只验证目录存在及操作系统访问标志，不自动创建或执行写盘测试。

GET /api/v1/health/live无需登录，只返回alive。GET /api/v1/health/ready需管理员audit.read，检查数据库迁移版本等于当前代码head、Redis可认证PING及artifact目录状态，依赖不就绪503、权限不足403、未登录401。数据库无法鉴权时只返回503，不提供内部连接信息。

就绪检查不证明Celery/协调器正在消费任务，也不证明线上数据源可用、磁盘空间充足或满足容量目标。仍需按任务回归和部署验收核实。该轮不发起供应商请求。

## 015：后台进程活动与服务状态

已有库备份后升级015_process_health。Celery收到worker_ready后每5秒记录进程活动，协调器在主循环中更新活动；均使用数据库时间，超过30秒未更新即失效。管理员“服务状态”显示依赖及Worker/协调器活动，可手动刷新。心跳只证明进程近期活动，不保证消费线程没有卡住；需结合真实任务执行结果。

启动前用operations.py --dependencies-only检查数据库/schema/Redis/目录；后台启动后用不带该参数的operations.py检查全部6项。就绪接口默认包含进程活动，因此仅启动API时会返回503。停进程后可能保留最长30秒活动窗口，恢复库中的旧心跳也需等待过期再判断；不要把备份中的心跳当作新进程证明。

完整check.ps1会清空隔离库测试心跳，启动真实Worker和协调器验证ready，跑浏览器后停止这两个测试进程，等待超时验证stopped。不会终止常驻业务进程。ApiOnly只验证表、超时逻辑及依赖，不启动真实后台进程。

## 日线查看样本校验（local-bars-v3）

隔离恢复演练现在在备份目录旁生成 `*-backup-recovery.json`。报告记录备份开始时刻、恢复前备份年龄、数据库导入及应用验证耗时、表数/行数和文件规模。观察恢复耗时包含数据库导入、逐表比较、文件复制校验及应用读取，不包含故障发现、人工决策、异地传输或生产切流。恢复前备份年龄不是已测生产 RPO。production_rpo_seconds 和 production_rto_seconds 保持 null。

旧版备份仍可校验和恢复，缺少开始时间时报告 checkpoint_age_seconds=null。演练报告单独保存，避免改变备份清单；重复报告路径拒绝覆盖。此工具不执行自动删除或轮换。

隔离集成验收可使用 check.ps1 -SyntheticOnly，跳过个人行情样本和真实在线探针。此命令仍会启动临时数据库及服务，须在该运行范围获准后执行。

沿用迁移 015。新任务质量记录使用 local-bars-v3，既有版本不回填。日线清单与文件不符、来源证据缺失或查看限制改变时拒绝发布或读取，继续使用 ARTIFACT_INVALID。受限刷新在裁剪前检查整个返回窗口。部分重叠的同一智兔样本映射可拓展覆盖期，日历和行情内容仍分版本保存。

仅验证离线样本时，在 platform/backend 使用已有 M1 环境运行以下命令。用例只访问临时文件和内存 SQLite，不调用真实供应商，也不验证 PostgreSQL 的排斥约束或任务并发。

```powershell
../.tmp/m1/Scripts/python.exe -B -m pytest -q -p no:cacheprovider test_daily_offline.py
```

## 备份留存预览

在 platform 运行 `.tmp/m1/Scripts/python backend/retention.py .tmp/backups --keep 3`，对直接子目录逐包校验，按带时区的完成时间从新到旧保留指定数量。输出 retained、cleanup_candidates 和 excluded_unverified；损坏、未完成及链接目录不进入清理候选。工具只读，不删除、不调度，keep 是本次预览参数，不代表已批准生产留存期限。散列不能证明备份可信来源，也不能替代恢复演练。

## 本机合成备份 I/O 基线

在 platform 运行 `.tmp/m1/Scripts/python backend/capacity.py --directory .tmp --output .tmp/capacity-report.json`。报告路径必须不存在。默认生成64个256KiB合成文件，测量备份创建（含源扫描、复制与完整校验）及单独复验，临时样本自动清理。参数限制最多256个文件、每文件最多1024KiB。报告记录环境、规模、耗时及吞吐，不含路径、凭据和业务数据。不访问数据库或网络，不触碰常驻库。

2026-12-14首次本机观测：16MiB创建2.165秒（7.391MiB/s），复验0.079秒（202.907MiB/s）。单次结果受缓存和磁盘状态影响，不是生产容量承诺；数据库导出、HTTP并发、Worker吞吐、磁盘耗尽及大规模数据仍未测。production_capacity保持null。

## 隔离 PostgreSQL / ASGI / 直接 Worker 基线

`check.ps1 -ApiOnly -SyntheticOnly` 现在执行 check_capacity.py，限定回环地址的qa_test，使用新建合成账号，预热后测40次鉴权任务列表查询（4并发）、24次串行任务提交、24项直接Worker执行（4并发）。每次响应及任务成功状态均验证；报告保存于本轮artifact目录旁的`*-capacity.json`，不覆盖已有报告。报告含数量、总耗时、吞吐与最近秩p50/p95；账号、密码和连接串不写入报告。样本保留于本轮临时库直到容器清理。

首次观测：查询159.13次/秒，p95约31.04ms；串行提交45.58次/秒，p95约34.56ms；直接执行120.72项/秒，p95约69.04ms。仅代表小规模本机合成样本，ASGI客户端不经过网络HTTP，execute.run不经过Redis/Celery消费。不能据此推算生产并发上限或队列端到端吞吐。生产容量保持null；真实队列吞吐、持续负载、大表与资源饱和仍待验收。

## 真实 Redis/Celery 有界负载基线

check.ps1在直接执行基线后运行check_queue_capacity.py，仍仅支持回环qa_test和回环Redis。新建合成身份并启动独立solo/concurrency=1 Celery进程；1项预热排除后，每批10项连续运行，达到15秒或300项即停止继续投放。单批30秒超时，进程退出或失败任务立即使验收失败；逐批验证成功状态和结果记录数。结束后finally停止本轮Worker，外围脚本清理临时容器。

报告`*-queue-capacity.json`保留各批与汇总吞吐、p50/p95、实际时长及数量。延迟从数据库提交开始到轮询观察成功，含排队和约10ms轮询误差；包含真实outbox发布、Redis、Celery消费与数据库结果提交，不含网络HTTP。批次之间等待完成后再投下一批，这是短时有界闭环负载，不代表开放到达压力、长期稳定性或生产最大容量。协调器发布由探针调用真实dispatch，未启动独立协调器进程。

首次真实队列观测达到300项上限：30批、12.289秒、24.411项/秒，p50=220.62ms、p95=335.57ms，全部成功。达到上限后提前结束，未运行满15秒；不能据此宣称长期容量通过。

## 真实HTTPS全链路短时负载

check.ps1新增check_https_capacity.py：临时自签证书仅作为本次客户端CA，校验证书及IP SAN，不关闭TLS校验、不修改系统信任库。API绑定随机回环端口，启动独立协调器与solo Celery，使用真实HTTPS登录、CSRF、任务提交及详情轮询。每批5项，预热排除后运行至30秒或1000项；单批30秒超时，任务失败、子进程退出、响应异常均使验收失败。证书文件放系统临时目录，最终删除；finally停止本轮子进程，外围脚本停止临时容器。

报告`*-https-capacity.json`记录逐批及汇总吞吐、p50/p95。端到端时延含HTTPS提交、协调器轮询、Redis消费、执行、结果提交及HTTPS轮询观察。该闭环短时测试不代表长期稳定性、开放到达压力或生产最大容量；生产容量保持null。不访问供应商和常驻数据库。

首次HTTPS全链路观测：27批135项全部成功，30.1986秒，4.4704项/秒，p50=1.0006秒、p95=1.1211秒。协调器空闲时1秒轮询，属于本次端到端路径的一部分；每批5项等待完成再投放，不能由该速率推断最大吞吐。未变更调度实现。

## 开发期与阶段验收

开发期间按改动选择类型检查、针对性测试及必要迁移验证。check.ps1保留为阶段集成验收入口；容量探针默认关闭，只有显式-Capacity才运行数据库/直接Worker、真实队列及HTTPS负载测量。阶段末完整验收示例：`./backend/check.ps1 -SyntheticOnly -Capacity`。旧文档中“check.ps1自动测容量”的历史描述由本条替代。

## 063：只走真实模型与真实数据

本节取代下文 016—019 与 M3-C 段落中“离线契约模型/固定离线响应/fixture 快照”的说明。AI 分析、联合选股、多智能体、工作流模型节点、策略草稿与诊断不再提供模拟模型输出：要么调用 DeepSeek 实网（受 20 元共享月上限与工作区预算约束），要么回放此前实网调用的不可变录制（0 费用，报告注明录制时间与来源任务）。基于真实指标的规则诊断/摘要保留，界面统一标注“不调用 AI”。合成行情、合成证券与 fixture 快照不能进入 AI 研究。

自动化测试不访问供应商：`check.ps1` 与 `conftest.py` 在本机回环端口启动 `deepseek_test_double.py`（DeepSeek 兼容替身），通过 `QUANTAI_DEEPSEEK_BASE_URL` 指向它；该变量只接受本机回环地址，部署环境不得设置。浏览器套件使用 `real_bars.py` 录制的 5 只 A 股 2024H2 真实日线（`fixtures/real_daily_bars.json`，腾讯公开日线+新浪复权因子），写入隔离的 PIT 湖并登记到各测试工作区；需要刷新录制时运行 `python real_bars.py record`。

升级前按既有流程停写、备份并 verify，再 `alembic upgrade head` 到 063；063 会停用历史模拟配置并生成同名 DeepSeek 配置。回退 063 在存在引用 DeepSeek 配置的运行时会拒绝，需恢复升级前备份。

## M2 本机模型配置（016）

本批仅支持离线契约模型配置，不调用真实模型。使用既有备份流程后执行Alembic upgrade head，再启动应用；不应把配置保存理解为真实分析成功。管理员可在正式工作区“研究模型配置”保存不可变配置版本，研究者仅可读取，最多展示最近50项。同名不同参数可形成多个版本，UUID为唯一版本引用。当前不含凭据、外部endpoint、预算和分析任务执行。

## M2 预算与预检（017/018）

新增预算配置与合成分析预检页面。需按原有备份流程后升级018，常驻库本轮未升级。预算按UTC自然月CNY、并发1—4；默认未配置阻止分析准入。预检目前只接受完整性通过的fixture快照和离线模型，日期固定为快照末日，结果不等于分析执行成功。预检消费与结算仅内部事务函数，尚无分析提交/真实模型调用；DeepSeek本轮明确禁止调用。迁移回退会删除预算/预检表，应仅用于隔离测试，不用于保留业务历史的运行库。

## DeepSeek 本机凭据与离线任务

D-049更新：`local-env.ps1`会从backend/deepseek.env.local（Git忽略）只读取`DEEPSEEK_API_KEY`、`QUANTAI_LIVE_MODELS_ENABLED`和`QUANTAI_TRADINGAGENTS_LIVE_ENABLED`三项进入进程环境；真实调用按上海时区自然月累计，硬上限20元，预留按保守上限、结算按实际用量，不自动重试。以下为019时期的原始说明。

用户授权凭据单独保存在backend/deepseek.env.local（Git忽略），不把内容粘贴进日志或版本库。当前分析只运行确定性离线契约报告；保存凭据不会启用真实调用。019迁移增加analysis_runs，需备份后升级；本轮未操作常驻数据库。回退019若已有分析任务会拒绝，防止丢失研究记录。

## TradingAgents 离线执行依赖

offline-evidence-v2 及多智能体桥接需要 Node 22 与固定提交引擎 `platform/vendor/tradingagents/locked-14413379`（可通过环境变量 `QUANTAI_TRADINGAGENTS_DIR` 覆盖，本地开发仍兼容旧路径 `.tmp/m0-tradingagents/locked-14413379`）。容器镜像在构建阶段通过 `npm ci --omit=dev` 安装依赖；缺失时任务失败，不自动下载、不回退伪造引擎成功。

M2回测阶段验收还需要独立的`.venv-m0-qlib`环境与只读参考dump脚本，详见platform/README.md。通用后端依赖不能代替量化引擎环境。新增M2数据结构需升级至023_fixture_inputs；不得在存在研究版本数据时强制降级丢弃来源或任务输入。
