# TSP 整体架构与依赖边界

基线为 [tick-stock-panel v0.5.0](../references/tick-stock-panel/README.md)，提交见 [04](04-LICENSE-ANALYSIS.md)。下文以该仓为根，后端短路径相对 `backend/app/`。证据为静态源码，测试仅查阅。未验证吞吐、稳定性或财务正确性。

## 1. 工作台如何运行

| 层 | 路径与入口 | 对 QuantAI 的意义 |
|---|---|---|
| Web | `frontend/package.json`、`frontend/src/main.tsx`。React 18、TypeScript、Vite，启动时加载源码扩展和运行时页面，使用 RouterProvider 与持久化 TanStack Query | 具备挂载研究页面、共用导航和请求缓存的基础。缓存隔离待核 |
| 服务 | [main.py](../references/tick-stock-panel/backend/app/main.py) 创建 FastAPI，注册中间件、路由、静态资源。`bootstrap/routers.py::CORE_ROUTERS` 汇集行情、选股、因子、挖掘、回测、策略、模拟盘、预警和任务等模块 | 同一应用中编排多个业务域，路由存在只证明入口存在 |
| 生命周期 | `_application_lifespan → bootstrap/lifespan.py::run_application_lifespan`。注入 DataStore、KlineRepository、QuoteService。依次可定位存储与种子、Provider 与扩展、行情与调度初始化 | `app.state.repo` 与后台服务共享工作区。替换仓储会影响启动、缓存及消费者 |
| 数据库与文件 | [repository/store.py](../references/tick-stock-panel/backend/app/repository/store.py) 的 DataStore 建立日线、分钟、复权、财务、用户和结果目录。`_open_database` 创建内存 DuckDB 并注册视图。`repository/__init__.py::KlineRepository` 组合日线、分钟、缓存、写入等 mixin | 行情文件与查询视图分离。引擎任务另用 SQLite，不能把内存 DuckDB 当共享业务数据库 |
| 任务 | `jobs/daily_pipeline.py::start_scheduler` 使用上海时区 AsyncIOScheduler。`services/engine_jobs/manager.py::EngineJobManager` 提供 preview、submit、dispatch_due。同目录 `storage.py::JobStore` 和 `schedules.py::ScheduleStore` 分别使用 jobs.sqlite3、schedules.sqlite3 | 有本机调度和持久化任务。普通回测另有进程入口，统一任务治理和多节点恢复待证 |
| 私有化部署 | `Dockerfile:13–45,80–94,112–138` 构建前端、复制四个本地包及 Codex CLI，uv 安装后由 Uvicorn 启动，端口 3018。`docker-compose.yml` 挂载 ./data。桌面入口见 `desktop.py` 与 `backend/pyproject.toml` 的 desktop extra | 默认镜像会带入独立授权组件。uv 冻结同步失败后可转普通同步，实际构建须另核版本 |
| 用户边界 | `services/auth.py` 文件说明、`set_password`、`verify_and_create_session` 采用单用户密码与会话，状态位于 user_data | 与私有单用户场景接近。团队和 SaaS 需另证用户、项目、密钥、文件、缓存、任务隔离 |

## 2. 数据从哪里进入研究

- **工作区日线。** `jobs/daily_pipeline.py::run_now` 按条件调用 `services/kline_sync.py::sync_and_persist_daily_batch`、`sync_adj_factor` 和 `indicators/pipeline.py::run_pipeline`。后者以 Polars 计算指标，见 `compute_indicators`。原始日线与 enriched 分目录，价格校验可直接定位 `jobs/daily_pipeline.py:77–114` 的 Parquet 读取与 raw_close 比较。
- **Provider。** `data_providers/capabilities.py::build_capability_matrix` 生成能力矩阵。内建 `data_providers/registry.py::get_provider` 只列 TickFlow，另有 `services/kline_sync.py::_selected_custom_daily_provider` 经 `data_providers/custom/loader.py::provider_has_dataset/get_provider` 选外置源。fuyao、TdxQuant 的 `plugins/fuyao/client.py:19`、`plugins/tdxquant/client.py:22` 仍导入 Tivelo Data。新增供应商与移除数据引擎是两项工作。
- **研究快照。** `services/engine_jobs/preparation.py::engine/source_provider` 创建 DataEngine，可接 RepositoryDailyProvider、RepositoryFactorProvider 和分钟源。发布引用见 `daily_snapshot.py::read_published_snapshot`。普通回测 worker 有快照时调用 `backtest/snapshot.py::SnapshotDailySource.open`，该模块同时依赖 Backtest 的 PortableSnapshotReader、Contracts 的 BarQuery 和 Data 的因子定义。存在版本入口，尚未证明每个历史时点的可见性。
- **实时与模拟。** `strategy/engine.py::StrategyEngine.run/run_all` 是策略入口。`services/quote_service.py:1618–1703` 分离模拟监控事件并调用 `strategy/paper_auto.py::on_rule_events`。账户与订单见 `api/paper.py`、`strategy/paper.py::get_account/create_order/save_order`。尚不能认定与历史回测共用同一撮合口径。

## 3. 普通策略回测由谁执行

| 步骤 | 可复查路径 | 边界 |
|---|---|---|
| 请求与准入 | [api/backtest.py:419–487](../references/tick-stock-panel/backend/app/api/backtest.py#L419) 的 POST `/api/backtest/strategy/run` → `strategy_run` → `make_worker_task("backtest", …)` → 限流后 `run_worker_task` | SSE 的 `strategy_stream` 也构造 worker 任务。进程控制和业务计算分开 |
| 跨进程 | `backtest/worker.py:268–336,409–430` 用 spawn 启动 `_worker_entry`，创建 StrategyBacktestService，分派 backtest、robust_optimize、walkforward | 普通任务经 `run_with_evidence → run → _run`，见 `backtest/strategy.py:1315–1390` |
| 日线 | `backtest/strategy.py:2274–2283` 选择独立候选或组合矩阵。[backtest/engine.py:796–807](../references/tick-stock-panel/backend/app/backtest/engine.py#L796) 的 `_execution` 构造 LegacySimulator 并注入分钟读取回调，`simulate_market_matrix:920` 转交执行 | 宿主控制数据装载和证据，关键计算进入外部 wheel。不能从接口推出精确账户内核已启用 |
| 分钟及其他调用方 | `backtest/strategy.py:1549,2409,2528` 直接调用 `minute_strategy.run_minute_backtest`。信号回测 `services/backtest.py:13–19` 另导入模拟及矩阵。因子 DSL、目录和优化限制见 `factors/dsl.py:24`、`factors/registry.py:22`、`backtest/guards.py:2` | 只替换 `_execution` 会漏掉分钟、信号、因子与优化路径 |

**启动就依赖五包。** `main.py → bootstrap/routers.py` 在模块加载时导入 `api/backtest.py` 和 `api/engine_jobs.py`。前者直接导入 Contracts、`backtest/price_basis.py → tivelo_backtest.research.matrix`、`enriched_generation.py → tivelo_data.legacy.repository_state`、`market_time.py → tivelo_market_cn.legacy`。后者导入 `services/engine_jobs/price_variants.py → tivelo_extensions.store`。这条静态导入链独立于用户是否提交任务。Pro 只在特定执行分支要求，见 [04](04-LICENSE-ANALYSIS.md)。

## 4. 扩展接口能做到什么

- `bootstrap/routers.py::register_routers` 注册 `/api/openapi.json`，默认 Tier A 仅列 Token 可达接口。`mcp-server/src/tsp_mcp_server/server.py::_call` 用 Bearer Token 请求搜索、日线、策略等 HTTP 路径。面板内部 API 不自动对 MCP 开放。
- `extensions/registry.py::BackendExtensionRegistrar` 提供 include_router、register_notification_formatter 和 register_ext_collector。`extensions/contracts.py::RepositoryAccess` 只声明 get_name_map。`extensions/loader.py` 有路由冲突检查。可扩展独立业务页面和 API，未见通用撮合器注册入口。前端示例见 `frontend/src/custom/tivelo/extension.tsx`。
- `services/ai_provider.py::generate_ai_text_with_tools` 与 `custom/assistant/` 提供工具调用接入点。多角色协作和独立研究评审机制留待 AI 专题，当前不计入已验证能力。
- 源码扩展与商业引擎包分开管理。后者经 `services/engine_installation.py`、`services/engine_activation.py` 引用 Tivelo Extensions。扩展边界参照 `docs/secondary-development.md` 第 2、4 节。

## 5. 图谱与源码交叉检查

GitNexus Cypher 定位 `api/backtest.py` 的 strategy_run，context 确认 worker 调用。过程 `Strategy_run → _weight` 展示 `slot → acquire → _weight`，对应 `services/heavy_job_limiter.py` 的准入分支。跨进程执行按 worker 源码续查。另用 context 确认 `run_application_lifespan → _bootstrap_storage_and_seeds`。

impact 上游查询默认排除测试。BacktestEngine._execution 深度 3 命中 11 个符号，直接 9 个。KlineRepository 深度 2 命中 102 个，直接 20 个。深度不同，不作比例比较。图谱无法覆盖包外 Rust、运行时插件和所有动态调用。相邻测试 `backend/tests/test_tivelo_data_bridge.py`、`test_tivelo_backtest_bridge.py` 分别检查对象同一性和固定数值委托，未运行。

## 6. 第二轮 · 普通日线快照能否还原历史决策

**结论。** 原始日线与复权因子能固定，单凭这份快照无法重建某日研究员当时能看到的全部输入。以下仅讨论 v0.5.0 工作区导入及普通日线策略。独立数据引擎的原生历史数据集、归档任务和授权动态回放有不同契约。

### 从供应商到本地工作区

GitNexus Cypher 确认 `jobs/daily_pipeline.py::run_now` 直接调用下列五个入口。context 另定位到 `api/kline.py::sync_batch/sync_symbol` 共用批量写入。各分支以源码条件为准。

| 入口 | 确认的行为 | 对研究的影响 |
|---|---|---|
| `_resolve_universe` | [daily_pipeline.py:142–165,208–218](../references/tick-stock-panel/backend/app/jobs/daily_pipeline.py#L142) 先更新证券维表，再合并自选并过滤指数。维表缺失时只剩自选。`services/instrument_sync.py:76–106` 全量写 instruments.parquet | 这是采集范围。新部署向过去回填时，不能据此证明退市证券和过去成分完整 |
| `sync_and_persist_daily_batch` | `run_now:221–365` 首次默认回溯 365 天，可指定起点修复，增量从最新日与检测到的最早坏日中取较早者。[kline_sync.py:296–304,345–461](../references/tick-stock-panel/backend/app/services/kline_sync.py#L345) 读日线偏好，外置股票源缺 daily 能力时报错，可走 iter_daily 或 get_daily。TickFlow 批量能力不足可返回 0 | 首次拉取不保证全历史。零行、失败和停牌需分别记录，不能把任务结束视为覆盖完整 |
| `sync_daily_by_quotes` | `run_now:312–325` 要求当天已有数据、未发现坏日、具备 QUOTE_POOL 且选用 TickFlow，才进入当日行情刷新分支 | 盘中观测与正式收盘版本要分开标识 |
| `sync_adj_factor` | `run_now:414–432` 跟随日线范围或回看 15 天。`services/kline_sync.py:690–743` 独立读取因子偏好。外置源缺因子能力时可走 TickFlow，股票因子返回空表则直接返回 0 和空列表 | 不可从日线偏好推断因子来源，也不能只凭空表判断没有公司行动 |
| `run_pipeline` | `run_now:506–530` 支持新日期与受影响股票重算。`indicators/pipeline.py:248–312` 按标的用当日累计因子除以输入序列末累计因子，空因子表直接返回原数据 | 固定末端锚点可能改变历史绝对价格。对价格阈值类信号须检查，不能据此推断所有收益率类信号都受影响 |

写入时，`services/kline_sync.py::_persist_daily_chunks` 暂存后按日合并，证券和交易日重复时保留后写行。`repository/writer_mixin.py:117–204` 对分区做合并更新。`_merge_adj_factor_store` 按证券与除权日保留末值，新增事件或因子变化超过 1e-9 会列入重算名单。**只读取更新后的工作区文件，无法找回先前被覆盖的观测。** 已发布的独立快照须另行区分。

### 快照固定了哪些信息

1. **独立引擎有时点查询能力。** [reader.py:128–152,231–252](../references/tick-stock-panel/packages/tivelo-data/src/tivelo_data/reader.py#L128) 的 SnapshotReader 先按 available_at 过滤再按业务键选最新修订，日线还检查最终状态和结束时间。`packages/tivelo-data/tests/test_snapshots.py:141–161` 用两版记录测试更正前后与旧快照。测试只查阅，未执行。
2. **从工作区回填有信息上限。** 在 `packages/tivelo-data/src/tivelo_data/` 下，`repository_daily.py:137,214–234` 把采集时间传给 V1BarAdapter，未指定 availability_field，`adapters/v1.py:165–187` 因此用入库时刻作为可见时间。`repository_factors.py:192–203,216–228` 也记录采集时刻。这样不会伪造旧时间，但无法恢复原始披露与过去的修订序列。
3. **普通快照允许部分日线。** [daily_snapshot.py:35–86](../references/tick-stock-panel/backend/app/services/engine_jobs/daily_snapshot.py#L35) 核对完成状态和清单指纹，要求两项输入的标的、预期来源与范围一致。累计因子必须完整，原始日线允许 partial。`backtest/snapshot.py:89–93` 能识别区间内整个标的缺失。逐股逐日缺口仍需结合交易日历和停牌记录核对。
4. **读取截止时间与复权锚点各固定一次。** [snapshot.py:38–106](../references/tick-stock-panel/backend/app/backtest/snapshot.py#L38) 以快照节点完成时间作为查询 as_of，以快照末日作为前复权锚点。普通入口仅支持 A 股前复权日线且排除分钟成交。GitNexus context 确认两个调用方为 `BacktestEngine.load_panel_for_backtest` 和 `load_market_data_matrix_for_backtest`。外部 PortableSnapshotReader 的具体实现未在本地核验。
5. **部分输入仍随工作区变化。** 同一方法为换手率或连续涨跌停读取本地维表及按需读取股本。`backtest/engine.py:398–414,521–552` 还会按路径加载财务数据和证券资料。运行证据可另记输入，普通日线快照 ID 单独不足以锁定全套研究环境。与[工程说明第 22–33 行](../references/tick-stock-panel/docs/engine-platform/workbench-research-jobs.md#L22)一致。

### 决定是否采用历史基线的反例

- **历史股本。** [share_capital.py:53–102](../references/tick-stock-panel/backend/app/share_capital.py#L53) 在 v0.5.0 仅按公告日期向后匹配，缺失时仍可能保留维表流通股本。日期精度也无法区分同日盘中和盘后。v0.3.37 同文件第 54–56 行先取 period_end，再以非空 announce_date 覆盖。若年末股本到次年才公告且公告日缺失，旧版可能从年末开始使用该值。
- **历史 ST。** `indicators/pipeline.py:775–799,839–884` 用维表名称生成每个证券一个风险警示标记。权威涨跌停价有日期判断，转用理论价时仍传入该标记。名称变化前后的历史状态无法仅从该名称证明。v0.3.37 同文件第 786、835 行也使用此模式。
- **历史标签复核。** 以 Git 只读查阅 v0.3.37 的 `jobs/daily_pipeline.py:141–165` 和 `indicators/pipeline.py:247–311`，仍按工作区维表选池、按末端累计因子前复权。退回旧标签不能解决以上问题。
