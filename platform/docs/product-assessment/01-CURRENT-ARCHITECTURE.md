# 01 — QuantAI 现有系统架构分析

> **分析范围**：`E:\self\QuantAI\platform`（迁移头 `045_alert_schedules`，RC-045 本机个人测试版基线）
> **分析方法**：基于真实源码、依赖锁文件、迁移脚本、入口配置与测试脚本的静态溯源；不以设计文档替代实际代码状态。

---

## 一、项目目录结构与工程划分

`platform/` 采用前后端分离目录、后端扁平脚本布局与多运行环境隔离结构：

```text
E:\self\QuantAI\
├── docs/                              # 任务书（含建设任务书、本次评估任务书）
├── references/                        # 9 个只读开源参考仓库（构建发布包时复制 qlib/dump_bin.py 及校验 TradingAgents commit）
└── platform/
    ├── backend/                       # Python FastAPI 单体 + Celery Worker + 独立脚本（160 个 .py 文件）
    │   ├── app.py                     # 2,310 行，集中定义全部 ~150+ HTTP/SSE 路由、鉴权、CSRF/Origin 中间件
    │   ├── worker.py                  # 404 行，Celery 消费者 + PostgreSQL 轮询协调器（主入口）
    │   ├── *.py                       # 65 个扁平业务/运维/检查脚本（无领域子包分层）
    │   ├── engines/                   # 12 个外部/子进程引擎适配脚本（TradingAgents、Qlib、Baostock）
    │   ├── migrations/versions/       # 45 个 Alembic 原始 SQL 迁移（001_identity → 045_alert_schedules）
    │   ├── test_*.py                  # 36 个 pytest 测试文件（其中 27 个接入 check.ps1）
    │   ├── requirements.lock          # API/Worker 主环境锁定依赖（49 个包）
    │   └── check*.ps1 / dev-https.ps1 # 隔离验收脚本（Docker PostgreSQL 16 + Redis 7）
    ├── frontend/                      # 独立 React/Vite/TypeScript 前端工程
    │   ├── index.html / workspace.html# 正式入口 → src/formal/main.tsx
    │   ├── prototype.html             # P0 Mock 交互原型入口 → src/main.tsx（独立保留）
    │   ├── src/formal/                # 正式前端业务页面（17 文件，核心集中在 extra/pages2/pages3/pages4）
    │   ├── src/identity/              # 早期控制台组件、词条与样式（部分仍被 formal 复用）
    │   ├── src/pages/ & src/mock/     # P0 Mock 原型页面与确定性 Mock 层（未混入 formal 入口）
    │   ├── identity-tests/            # 正式前端 Playwright E2E（9 个 spec + helpers.ts）
    │   └── e2e/                       # P0 原型 Playwright E2E（9 个 spec）
    ├── experiments/m0/                # M0 离线验证脚本与 Qlib Python 3.11/3.12 依赖锁（被正式 engines/ 直接 import！）
    ├── deploy/linux/                  # Linux 部署准备脚本（systemd/nginx/Dockerfile，停留在 033 基线）
    ├── docs/                          # 48 份既有设计、决策（13-DECISIONS）、里程碑与测试版文档
    ├── run.ps1                        # 本机 Windows 托管运行与发布维护 CLI 入口
    ├── .tmp/                          # 本机运行态、API venv (.tmp/m1)、固定 TradingAgents Node 产物、临时产物
    └── .venv-m0-qlib/                 # 独立的 Qlib + LightGBM + Baostock Python 3.12 虚拟环境
```

**关键结构事实**：
1. **后端运行期依赖 `experiments/m0/`**：`backend/engines/qlib_local.py:11` 和 `backend/engines/train_local.py:18` 直接执行 `sys.path.insert(0, str(PLATFORM / 'experiments' / 'm0'))`，导入 `verify_qlib_pipeline` 与 `verify_qlib_model_backtest`。实验代码已实质承担正式计算内核职责。
2. **后端运行期依赖 `.tmp/m0-tradingagents/` 与 `references/TradingAgents`**：`backend/engines/tradingagents_offline.mjs:11-24` 从 `platform/.tmp/m0-tradingagents/locked-14413379` 加载编译后的 `dist/`，且若缺少 `pinned-source-tree.json` 会回退调用 `git ls-tree` 校验 `references/TradingAgents`。

---

## 二、技术栈与关键组件核查（设计文档 vs 真实实现）

| 技术维度 | 原设计基线（`docs/06`） | 实际源码实现 | 关键源码证据 |
| --- | --- | --- | --- |
| **前端技术栈** | React/TS/Vite/AntD、Lightweight Charts、ECharts、i18next | **完全一致**：React 18.3.1、TS 5.6.3、Vite 5.4.8、AntD 5.21.6、ECharts 5.5.1、Lightweight Charts 4.2.0、Zustand 4.5.5、i18next 23.15.1 | `platform/frontend/package.json` |
| **后端框架** | FastAPI + SQLAlchemy + Alembic 模块化单体 | **扁平单体**：FastAPI 0.168.0、Uvicorn 0.56.0、Pydantic 2.14.4、SQLAlchemy 2.1.10、psycopg 3.3.10、Alembic 1.20.1 | `platform/backend/requirements.lock`、`app.py` |
| **ORM 与数据访问** | 领域模块含仓储接口 | **零 ORM 模型**：全部使用 SQLAlchemy Core 原生 `text("SQL...")` 拼接/参数化查询，无 Declarative/Table 元数据定义，业务与 SQL 混写于单文件模块中 | `app.py`、`tasks.py`、`paper.py`、`pit_data.py` |
| **数据库与迁移** | PostgreSQL + 可回退迁移 | PostgreSQL 16（需 `btree_gist` 扩展用于 `instrument_aliases` 排斥约束）；45 个纯 SQL Alembic 迁移（`001`—`045`），共约 **83 张表**（含 `alembic_version`） | `migrations/versions/001_identity.py`—`045_alert_schedules.py` |
| **金融数据存储** | Parquet + DuckDB 固定 manifest 查询 | **仅 Parquet + JSON Manifest + 本地文件目录，未引入 DuckDB**。数据读取直接使用 `pyarrow.parquet.read_table(...).to_pylist()` 全量读入 Python 内存 | `snapshots.py`、`pit_backtest.py:40-47`、`screens.py:51`（全库 `duckdb` 命中 0 次） |
| **缓存机制** | Redis 作 broker、缓存、限流协调 | **无应用级行情/查询缓存**。Redis 7 仅作 Celery broker 及 `operations.py:33` 健康 PING 检查；登录限流直接写 PostgreSQL `login_limits` 表 | `Grep("import redis")` 仅命中 `operations.py:9`；`app.py:136-147` |
| **异步任务机制** | PostgreSQL 状态真源 + Outbox + Celery + 租约/fencing | **实现扎实**：PostgreSQL `tasks`/`task_attempts`/`outbox`/`task_events`/`task_results`；`worker.py` 独立协调器 1 秒轮询 `dispatch()`（`FOR UPDATE SKIP LOCKED`）、`tasks.recover()` 租约回收、`task_schedules.dispatch_due()`；Celery Worker 以 `--pool=solo --concurrency=1` 单线程消费 | `tasks.py`、`worker.py:86-404`、`runtime.py:140` |
| **实时事件与进度** | SSE 按 `seq` 重放 + Redis pub/sub 低延迟提示 | **仅 PostgreSQL 1 秒轮询 SSE，无 Redis pub/sub**：`GET /api/v1/tasks/{task_id}/events` 支持 `Last-Event-ID`/`after` 游标与过期 409；内部 `asyncio.sleep(1)` 轮询数据库；AI 节点步骤通过 044 迁移写入 `task_events.payload` | `app.py:424-475`、`worker.py:193-197` |
| **API 设计** | REST `/api/v1`、统一信封、幂等、游标分页 | 统一 `{"meta":{"request_id","schema_version":1},"data"| "error"}` 响应信封；写接口普遍要求 `Idempotency-Key`（UUID）+ `input_hash` 冲突 409；列表普遍使用稳定游标分页；但全部 **~150+ 路由堆叠在 `app.py` 单文件（2,310 行）**，未按 `APIRouter` 拆分 | `app.py:67-75`、`app.py:103-2310` |
| **AI 引擎** | TradingAgents（TS）多智能体 + CN WorkflowEngine 评估 | **壳层集成 + 单次 LLM 调用**：通过 `subprocess.Popen(['node', 'tradingagents_offline.mjs', ...])` 启动锁定版 TradingAgents v1.0.2（commit `14413379`），但传入 `providers: {}, catalog: { agents: [], skills: [] }`，且 `deepseekTransport` 硬性限制 `calls.count == 0`（单次调用）；另有直连 DeepSeek 的 `deepseek_evidence.py`；自定义工作流图 `workflow_versions.execute_graph` 仅限离线模式，不支持在线大模型。**未集成 TradingAgents-CN** | `engines/tradingagents.py`、`engines/tradingagents_offline.mjs:131-160`、`workflow_versions.py:113-145`、`deepseek_evidence.py` |
| **量化引擎** | Qlib 训练/预测/回测 + 平台数据/规则适配 | **真实调用 Qlib 0.9.7 + LightGBM 4.7.0 + sklearn，但仅限合成数据**：通过独立 `.venv-m0-qlib` 子进程执行 `train_local.py`/`qlib_local.py`/`predict_backtest_local.py`，真实使用 `DatasetH`/`DataHandlerLP`/`LGBModel`/`R.start` 与只读 `references/qlib/scripts/dump_bin.py`；然而输入被 `datasets.py` 锁死在 `synthetic_multi` 随机游走标的（`SYNTH_0`..`SYNTH_N`），固定 4 个价量因子（`feature_contract.py`） | `datasets.py:14-39`、`engines/feature_contract.py`、`engines/train_local.py:42-110`、`engines/qlib_local.py` |
| **策略与回测引擎** | 规则/因子/ML 策略 + 基线/严格回测 | **双轨并行、未统一**：① 合成世界支持 `close_momentum` 与 `prediction_topk_dropout`，可走内置撮合或 Qlib 引擎，含版本化与对比（`strategy_versions.py`、`versioned_runs.py`、`backtest_comparisons.py`、`backtest_metrics.py`）；② 真实 A 股 PIT 轨道（`pit_backtest.py`）仅支持 `close_momentum` 与 `valuation_value`，运行在内置日频回测器上，无法接入 Qlib ML 与版本对比 | `strategies.py:30-79`、`backtests.py`、`pit_backtest.py`、`worker.py:233-267` |
| **用户与权限管理** | 单部署多 Workspace、Cookie 会话、CSRF/Origin、RBAC | 3 个固定角色（`admin`/`researcher`/`viewer`）+ 22 项细粒度权限（`role_permissions` 表）；Argon2 密码散列；`__Host-qa` Secure/HttpOnly/SameSite=Strict Cookie；写请求强制校验 `Origin` 与 `X-CSRF-Token`；支持 `logout-all`、跨标签广播、本机建账号；无邮件邀请、无 OIDC | `app.py:45-150`、`migrations/versions/001_identity.py`—`040_pit_data.py` |
| **配置与密钥管理** | 配置外置、加密存储/secret_ref | 环境变量驱动（`QUANTAI_DATABASE_URL`、`QUANTAI_BROKER_URL`、`QUANTAI_ORIGIN`、`QUANTAI_ARTIFACT_ROOT`、`ZHITU_API_TOKEN`、`DEEPSEEK_API_KEY`）；由本机 Git 忽略文件 `.env.local`/`deepseek.env.local`/`local-env.ps1` 载入；`operations.validate_config()` 启动门禁；子进程隔离环境仅透传必要凭据。**无 KMS/数据库加密密钥存储** | `operations.py:12-27`、`pit_data.py:49-60`、`engines/tradingagents.py:25-29` |
| **日志与异常处理** | 结构化日志、脱敏、request_id 串联 | `runtime.py:104-122` 实现 `RotatingFileHandler` + 敏感凭据正则脱敏（JSON 行格式）；`app.py` 统一拦截 `RequestValidationError`(422) 与 `OperationalError`(503)；**短板**：`worker.py` 多处 `except (ValueError, OSError, SQLAlchemyError)` 捕获后仅落模糊错误码（如 `PIT_PREPARE_FAILED`、`TRAIN_FAILED`），未打印异常堆栈到日志，排障难度高 | `runtime.py:104-123`、`worker.py:171-185, 296-298` |
| **部署架构** | 模块化单体 + 独立 Worker + 反向代理 | Windows 本机托管为主：`run.ps1` → `runtime.py` 用 Win32 Job Object（`KILL_ON_JOB_CLOSE`）托管 `uvicorn api` + `celery solo worker` + `worker.py coordinator` + `runtime_web.py` HTTPS 代理；支持离线发布包（`release_bundle.py`，含 API/Qlib 双 wheelhouse + 冻结 Node 制品）；`deploy/linux/` 有 systemd/nginx 模板但仍停留在 **033 迁移版本**且内含硬编码内网 IP | `runtime.py:43-148`、`release_bundle.py`、`deploy/linux/README.md:24-25` |
| **测试体系** | 后端单测/集成、迁移往返、恢复演练、E2E、容量 | 工程测试体量可观：36 个后端 `test_*.py`、9 个正式 Playwright E2E（`identity-tests/`）、9 个原型 E2E（`e2e/`）、迁移 `head→base→head`、pg_dump/pg_restore 恢复验证、Redis pause 故障注入、容量压测脚本。**但发现覆盖缺口**：主回归入口 `check.ps1:38` 仅运行 **27/36** 个测试文件，最新的 9 个真实数据/Beta 测试文件（含 `test_pit_data.py`、`test_pit_backtest.py`、`test_stock_research.py`、`test_workflow_admission.py`、`test_public_news.py` 等）**未纳入 `check.ps1`** | `check.ps1:33-38`、`backend/test_*.py` 清单 |

---

## 三、基于真实源码的系统架构图

```mermaid
flowchart TB
    subgraph Client["浏览器客户端 (React 18 + AntD 5 + ECharts/LightweightCharts)"]
        UI["正式前端 src/formal/* (HashRouter, 16一级菜单/44+路由)"]
        Proto["P0 Mock 原型 /prototype.html (独立保留, 不接后端)"]
    end

    subgraph WebEdge["HTTPS 接入层"]
        Proxy["runtime_web.py (本机HTTPS反向代理) / Vite Dev Proxy / Nginx(Linux待更新)"]
    end

    subgraph AppTier["API 与异步任务层 (.tmp/m1 Python 3.12 venv)"]
        API["app.py (FastAPI 单体, 2310行, ~150+路由, CSRF/Origin/Session/RBAC)"]
        Coord["worker.py Coordinator (1s 轮询: outbox派发/租约回收/调度/联合汇总)"]
        Worker["Celery Worker (--pool=solo, --concurrency=1, 单任务消费)"]
    end

    subgraph Storage["持久化与消息基础设施"]
        PG[("PostgreSQL 16\n83张表 / 45迁移\n状态真源+Outbox+审计+账本")]
        Redis[("Redis 7\n仅作 Celery Broker\n无业务查询缓存")]
        FS[("本地 Artifact 文件系统\nParquet + manifest.json\n+ 模型/预测/原始抓取文件")]
    end

    subgraph SubprocessEngines["隔离计算子进程环境"]
        NodeTA["Node.js v22 子进程\ntradingagents_offline.mjs\n(TradingAgents 1.0.2 壳层\nagents=[], providers={}, 限1次调用)"]
        QlibEnv[".venv-m0-qlib Python 3.12 子进程\ntrain_local / qlib_local / predict_backtest_local\n(Qlib 0.9.7 + LightGBM + sklearn)"]
        BaoEnv[".venv-m0-qlib 子进程\nbaostock_local.py\n(日频估值 + 上市/退市日)"]
    end

    subgraph External["外部数据源与大模型 (受控按需/手动)"]
        Zhitu["智兔免费档 API\n(目录/单股日线/实时/财报)"]
        Scrapers["公开抓取 (无上游授权)\n腾讯日线 / 新浪复权因子\n巨潮/东财/财联社/华尔街见闻"]
        DeepSeek["DeepSeek API (deepseek-flash)\n20元/上海自然月共享硬上限"]
    end

    UI --> Proxy --> API
    API -->|SQLAlchemy Core raw SQL| PG
    API -->|SSE 1s 轮询 task_events| PG
    API -->|Parquet 读取/下载| FS
    API -->|按需实时行情 / 手动证据分析| Zhitu
    API -->|手动 deepseek-evidence| DeepSeek

    Coord -->|1s轮询 outbox / recover / schedule| PG
    Coord -->|Celery delay| Redis --> Worker
    Worker -->|fencing_token 租约读写| PG
    Worker -->|读写 Parquet/模型产物| FS

    Worker -->|subprocess| NodeTA
    NodeTA -.->|mode=deepseek_live, 最多1次| DeepSeek
    Worker -->|subprocess| QlibEnv
    Worker -->|subprocess| BaoEnv
    Worker -->|pit_prepare / online_sync| Zhitu
    Worker -->|pit_prepare / news_import| Scrapers
```

---

## 四、模块依赖图与“双世界割裂”现状

对真实代码调用关系进行梳理后，QuantAI 当前最核心的结构性特征是：**存在两条几乎完全平行的业务数据世界，且尚未打通**。

```mermaid
flowchart LR
    subgraph World1["世界 A：合成研究与仿真闭环 (SYNTH_0..SYNTH_N, 高度自洽但非真实市场)"]
        D1["datasets.py\n(synthetic_multi 随机游走)"]
        F1["feature_contract.py\n(固定4价量因子)"]
        T1["trainings.py -> train_local.py\n(真实 Qlib + LightGBM)"]
        P1["predictions + prediction_backtests.py\n(Qlib 预测回测)"]
        S1["strategy_versions + versioned_runs\n+ backtest_comparisons.py"]
        J1["joint_screens.py\n(SYNTH预测 + TradingAgents单次评估)"]
        PF1["portfolios.py\n(硬编码 SYNTH_0..3)"]
        PA1["paper.py\n(硬编码 SYNTH_0..3, session 0..47)"]
        AL1["news_alerts.py\n(对 paper_accounts 状态评估预警)"]
        D1 --> F1 --> T1 --> P1 --> S1
        P1 --> J1 --> PF1 --> PA1 --> AL1
    end

    subgraph World2["世界 B：真实 A 股局部闭环 (个人受限免费/公开抓取源)"]
        Z1["zhitu_online.py / snapshots.py\n(单股快照 Parquet)"]
        Z2["zhitu_realtime.py\n(按需单股实时行情)"]
        PIT1["pit_data.py\n(腾讯日线+新浪复权+智兔财报+Baostock估值)"]
        PB1["pit_backtest.py\n(close_momentum / valuation_value\n内置撮合, 未接 Qlib/对比)"]
        AN1["analyses.py / deepseek_evidence.py\n(单股日线 -> 单次 DeepSeek 分析)"]
        PN1["public_news.py\n(四源抓取 + 中文关键词字典打标)"]
        Z1 --> AN1
        Z1 --> MK["行情列表 / 自选 / 个股详情6标签"]
        Z2 --> MK
        PIT1 --> MK
        PIT1 --> PB1
        PN1 --> MK
    end

    World2 -. "尚未接通!\n真实A股无法进入 Qlib训练/联合选股/组合/模拟交易/真实行情预警" .-x World1
```

### 模块耦合与连通性汇总

| 模块关系类型 | 具体模块 | 真实代码事实 |
| --- | --- | --- |
| **高内聚独立实现** | 认证/RBAC/审计（`app.py`、`001_identity`）、任务状态机与 Outbox（`tasks.py`、`worker.py`）、备份/恢复/发布包（`backup.py`、`release_bundle.py`、`runtime.py`） | 基础设施工程质量高，事务边界、幂等键、`fencing_token` 租约与校验哈希体系一以贯之 |
| **强耦合集中模块** | `app.py`（2,310 行）、`worker.py`（404 行 `execute()` 单函数 280 行 `if/elif` 分支）、前端 `extra.tsx`/`pages2`/`pages3`/`pages4`（单文件 1,957—2,859 行） | 所有业务域路由与执行分发硬编码集中在少数超大文件中，后续扩展维护摩擦大 |
| **运行期耦合实验目录** | `engines/qlib_local.py`、`engines/train_local.py` → `experiments/m0/verify_qlib_*.py`；`engines/tradingagents_offline.mjs` → `.tmp/m0-tradingagents/` | 正式引擎直接依赖实验脚本与 `.tmp` 目录路径 |
| **尚未真正接通的断点** | ① 真实 A 股 PIT 数据 → 量化数据集/因子/Qlib ML 训练预测<br>② 真实 A 股/PIT 策略 → 策略版本体系 & 多回测对比<br>③ 真实 A 股候选 → AI 多智能体投研 & 联合选股<br>④ 真实 A 股行情/策略信号 → 投资组合 & 模拟交易 & 实时监控预警<br>⑤ 资讯主题（代码键）→ AI 个股研究（`instrument_id` UUID 键）<br>⑥ AI 投研 → 量化因子/模型预测/回测结果读取（目前 AI 仅收日线数组，看不到量化研究产出） | 见上文及各模块源码行号证据 |

---

## 五、核心业务调用链与数据流图

### 调用链 1：异步任务统一提交与执行（全平台骨架）
`Frontend (with Idempotency-Key + X-CSRF-Token)` → `app.py`（验 Origin/CSRF/Session/RBAC） → 业务模块 `submit()`（同事务写 `tasks` + 业务输入表 + `task_attempts` + `outbox` + `task_events('queued')`） → `worker.py` Coordinator（1s 轮询 `outbox FOR UPDATE SKIP LOCKED`） → `Redis` → `Celery solo Worker`（`tasks.claim()` 拿 `fencing_token`） → 业务计算 / 子进程引擎 → `tasks.finish()`（行锁 `FOR UPDATE OF t` 防取消竞态 + 校验租约 + 写 `task_results` + `task_events('succeeded'|'failed'|'cancelled')`） → `GET /api/v1/tasks/{id}/events`（1s DB 轮询 SSE 推送前端）。

### 调用链 2：真实 A 股时点回测（当前最接近真实业务的路径）
`POST /api/v1/pit-datasets` → `pit_data.submit()` → `worker.py (operation='pit_prepare')` → `pit_data.result()`（调智兔 `/hs/list/all` + 财报 `plrq`、腾讯 `astock_market.py` 日线、新浪复权因子、子进程 `engines/baostock_local.py` 估值与上市退市日） → 写 `{ARTIFACT_ROOT}/{space}/pit/{id}/{bars,fundamentals,valuations}.parquet` + `manifest.json` → 写 `pit_datasets` 表 → `POST /api/v1/backtests (engine='pit')` → `worker.py` → `pit_backtest.result()`（校验 SHA-256、按上市/退市日过滤、执行 `close_momentum` 或 `valuation_value`） → 写 `task_results`。

### 调用链 3：AI 个股研究（当前实际路径）
`POST /api/v1/analyses/precheck`（锁定 `snapshot_sha256`、`instrument_id`、`model_config`、`workflow_version_id`、`as_of`、预算版本，签发 10 分钟一次性 token） → `POST /api/v1/analyses`（事务内消费 token + 写 `budget_reservations` + `analysis_runs` + `tasks`） → `worker.py (operation='analysis')` → 若为 `offline-evidence-v2` + `deepseek_live`：读 `bars.history()` raw 日线 → `live_model_budget.reserve()`（20元/月共享预算） → `engines/tradingagents.py` 起 Node 子进程 `tradingagents_offline.mjs` → **发 1 次 POST 至 `https://api.deepseek.com/chat/completions`** → `live_model_budget.settle()` → `analyses.report()` 持久化为 `task_results` → `reports.py` 只读查询并重算 SHA-256 防篡改。

---

## 六、现有架构客观评价

### 1. 无需调整的合理设计（应坚决保留）
- **PostgreSQL 为状态真源 + Outbox + `fencing_token` 租约回收**：工程严谨度极高，比常规原型或多数开源 Web 项目更抗崩溃与并发竞态（`tasks.py`、`worker.py`）。
- **版本化不可变产物 + SHA-256 完整性校验**：快照、模型、预测、策略版本、报告、模拟账本链（`paper_ledger` 含 `previous_sha256`）均具备防篡改与溯源基础。
- **预算原子预留与硬上限护栏**：`research_budgets.py` 与 `live_model_budget.py` 先预留后结算、避免失控计费，适合作为个人/团队私有化平台基座。
- **安全与权限基本盘**：Argon2、Secure/SameSite Cookie、CSRF + Origin 校验、Workspace 隔离、敏感凭据脱敏与子进程环境隔离设计规范。
- **隔离运行环境理念**：将 Qlib/LightGBM（重依赖、科学计算）与 API 主服务分离 venv、将 Node 引擎隔离子进程，避免了依赖地狱。

### 2. 必须修复的架构问题（高优先级）
- **P0/P1 架构割裂——合成世界与真实 A 股世界未统一**：`datasets`、`trainings`、`joint_screens`、`portfolios`、`paper` 硬编码 `SYNTH_*` 标识与 `0..47` 会话号，导致平台主体业务闭环无法运行在真实 A 股数据上。
- **AI 引擎名实不符**：引入了 Node 进程运行 TradingAgents 壳层，但禁用其所有 Agent/Skill/Provider 且锁死为单次调用，既背负了 Node 跨语言子进程运维复杂度，又没有获得多智能体投研能力。
- **后端缺少统一金融数据服务抽象与 DuckDB/列式查询层**：各业务直接用 PyArrow 把 Parquet 全量 `to_pylist()` 读进 Python 内存，面对全市场（5,000+ 股票 × 多年日线/财务/估值）将立即遭遇内存与延迟瓶颈。
- **Celery `--pool=solo --concurrency=1` 单线程瓶颈**：当前所有耗时任务（PIT 准备、Qlib 训练、AI 外部请求、同步、模拟步进）共用单个队列和单并发 Worker，一个慢任务（如 30 秒训练或 PIT 抓取）会阻塞全平台所有轻量任务（如预警评估、登录统计、AI 请求）。
- **回归测试入口遗漏最新 9 个核心测试文件**：`check.ps1` 未包含 `test_pit_data.py`、`test_pit_backtest.py`、`test_stock_research.py`、`test_workflow_admission.py`、`test_public_news.py` 等文件，存在回归盲区。

### 3. 建议优化的架构问题（中优先级）
- **代码组织去巨石化**：将 `app.py`（2,310 行）按领域拆分为 FastAPI `APIRouter` 子包，将 `worker.py` 任务分发改为注册表模式，将正式引擎与 `experiments/m0/` 解耦并移入正式包目录。
- **前端大文件拆分**：将 `extra.tsx`（2,859 行）、`pages3.tsx`（2,545 行）、`pages4.tsx`（2,498 行）、`pages2.tsx`（1,957 行）按业务模块拆分，清理不再使用的 `src/identity/` 遗留文件。
- **错误日志与可观测性增强**：`worker.py` 捕获异常时记录结构化 traceback（脱敏后），避免只留泛化错误码。
- **补齐 Redis 缓存与事件推送**：对高频读（证券目录、日线行情、实时行情短 TTL）引入 Redis 缓存；SSE 辅以 Redis Pub/Sub 通知减少 1 秒轮询延迟与数据库压力。
- **更新 Linux 部署基线**：`deploy/linux/` 从 `033` 升级对齐到 `045+`，移除 `deploy/linux/README.md` 中的硬编码内网 IP 示例。
