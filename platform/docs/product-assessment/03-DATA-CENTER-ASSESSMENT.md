# 03 — 金融数据中心与真实数据调用链评估

> **分析阶段**：阶段 2（只读源码深度审计）
> **核心审计对象**：`snapshots.py`、`bars.py`、`market_reference.py`、`zhitu_online.py`、`zhitu_realtime.py`、`zhitu_fundamentals.py`、`astock_market.py`、`pit_data.py`、`engines/baostock_local.py`、`engines/baostock_process.py`、`public_news.py`、`stock_research.py`、`task_schedules.py`、`app.py`（数据相关路由）、`worker.py`（数据任务分支）

---

## 一、核心结论：是否具备统一金融数据中心？

**结论：尚未具备真正的统一金融数据中心，当前处于“多套独立脚本并存 + 双轨孤立本地文件存储”状态（综合成熟度 L2）。**

现有实现分为两套互不打通的数据存储与消费管道，业务模块各自直接调用底层抓取或直接解析 Parquet 文件：
1. **快照管道（M1 演进）**：`zhitu_online.py` / `snapshots.py` → `{ARTIFACT_ROOT}/{space}/{artifact_id}/bars.parquet` + `manifest.json` → 绑定 `instruments`/`instrument_aliases`/`calendar_versions` → 供行情列表、自选、个股日线、单股 AI 证据消费（**强制 `backtest_allowed=False`**）。
2. **PIT 时点数据集管道（D-047—049 演进）**：`pit_data.py` 直接串联智兔目录/财报、腾讯日线（`astock_market.py`）、新浪复权因子（`astock_market.py`）和 Baostock 估值（`engines/baostock_process.py`） → 打包至 `{ARTIFACT_ROOT}/{space}/pit/{dataset_id}/` → 仅供 `pit_backtest.py` 与 `stock_research.py` 消费（**强制 `backtest_allowed=True`**，但不更新证券主数据、行情列表、自选或量化 ML 数据集）。
3. **直连按需通道**：`zhitu_realtime.py` 由 `app.py:613` 在 API 进程内同步直连外部 HTTP；`public_news.py` 由 `news_alerts.py` 写入 PostgreSQL `news_items`/`news_sources`，无统一数据接入网关。

---

## 二、真实数据完整调用链核查

```mermaid
flowchart LR
    subgraph Sources["外部数据源 (6 个上游, 无统一 Provider 抽象)"]
        S1["智兔免费档 API\n/hs/list/all\n/hs/history/{code}/d/{n,br}\n/hs/real/ssjy/{bare}\n/hs/instrument/{bare}\n/hs/fin/* & /hs/gs/cwzb"]
        S2["腾讯公开接口\nifzq.gtimg.cn\nnewfqkline/get"]
        S3["新浪公开接口\nfinance.sina.com.cn\nqfq.js / hfq.js"]
        S4["Baostock 公开接口\nquery_stock_basic\nquery_history_k_data_plus"]
        S5["公开资讯 4 源\n巨潮 / 东财 / 财联社 / 华尔街见闻"]
    end

    subgraph Collectors["分散采集脚本 (各自重复实现 HTTP/NoRedirect/校验)"]
        C1["zhitu_online.py"]
        C2["zhitu_realtime.py"]
        C3["zhitu_fundamentals.py"]
        C4["astock_market.py"]
        C5["engines/baostock_local.py\n(Qlib venv 子进程)"]
        C6["public_news.py"]
    end

    subgraph LocalStore["双轨孤立本地存储 (无 DuckDB / 无 Redis 缓存)"]
        ST1["Snapshot 存储\n{ROOT}/{space}/{artifact}/bars.parquet\n+ PG: snapshots/instruments/calendars"]
        ST2["PIT Dataset 存储\n{ROOT}/{space}/pit/{id}/\nbars/fundamentals/valuations.parquet\n+ manifest.json (内嵌新浪复权因子)"]
        ST3["PG news_items / news_sources"]
        ST4[".tmp/zhitu-online-captures/*.json\n(原始响应无清理/未纳入备份)"]
    end

    subgraph Consumers["下游消费端"]
        U1["行情列表/自选/个股日线 (bars.py)"]
        U2["个股实时行情 (app.py 直调)"]
        U3["个股财报/资讯 (存在 local_symbol BUG!)"]
        U4["单股 AI 证据研究 (analyses / deepseek_evidence)"]
        U5["PIT 规则回测 (pit_backtest.py)"]
        U6["Qlib ML / 联合选股 / 组合 / 模拟 / 预警\n(完全未接入真实数据!)"]
    end

    S1 --> C1 --> ST1 --> U1
    C1 --> ST4
    S1 --> C2 --> U2
    S1 --> C3 --> ST2
    C3 --> ST4
    S2 --> C4 --> ST2
    S3 --> C4 --> ST2
    S4 --> C5 --> ST2
    ST1 --> U4
    ST2 --> U5
    ST2 -. "BUG: local_symbol 无后缀导致永远 NOT_CN_LISTED" .-x U3
    S5 --> C6 --> ST3 -. "BUG: cnResearchKey 匹配失败" .-x U3
    ST2 -. "未接通" .-x U6
```

---

## 三、金融数据中心 25 项能力逐项核查

| 能力项 | 成熟度 | 源码实现现状与证据 | 关键缺口与风险 |
| --- | --- | --- | --- |
| **数据源管理** | L2 | `source_settings` 表与 `GET/PUT /data-sources` 仅硬编码枚举 `'fixture','zhitu'`（`app.py:1003, 1008`） | 腾讯、新浪、Baostock、巨潮/东财/财联社/华尔街见闻全部游离在数据源管理之外；`pit-datasets` 接口甚至不检查 `zhitu` 是否被禁用 |
| **Provider 统一接口** | L0 | 无基类/Protocol/注册表。`zhitu_online.py`、`zhitu_realtime.py`、`zhitu_fundamentals.py`、`pit_data.py`、`astock_market.py`、`public_news.py` 各自复制 `NoRedirect` + `urllib.request` + 响应校验逻辑 | 同一智兔 HTTP 抓取逻辑重复写了 4 份，无法统一管理超时、重试、代理、鉴权与指标 |
| **数据源能力声明** | L0 | 无机器可读能力清单（支持市场、频率、复权、字段、配额） | 上游无法按能力自动路由 |
| **API Key 管理** | L1 | 仅支持环境变量或本机 `.env.local` 读取 `ZHITU_API_TOKEN`（`pit_data.py:49-60`）；`zhitu_online.py:45` 仅读 `os.environ`，甚至不读 `.env.local` | 无 UI/加密库管理；`zhitu_online` 与 `pit_data` 读 Token 行为不一致 |
| **数据源测试** | L0 | 无数据源连通性测试接口（对比 AI 管理已实现 DeepSeek 连通性探针） | 只能提交真实同步任务试错 |
| **多数据源路由 / 主备切换** | L0 | 完全硬编码：日线快照走智兔，PIT 日线写死腾讯，复权写死新浪，财报写死智兔，估值写死 Baostock | 任一公开爬取接口变更或限流即整条链路失败，无降级回退 |
| **全量数据初始化** | L0 | `pit_data.py:28` 限制 `MAX_UNIVERSE = 200`；`zhitu_online.py` 仅单股且 `MAX_HISTORY_DAYS = 366` | 无法初始化全市场 5,000+ A 股基础库 |
| **历史数据同步** | L2 | ① `zhitu_online.py` 单股最多 366 天（`n` + `br`）；② `astock_market.tencent_daily()` 按 `WINDOW_BARS=640` 翻页抓取全历史（最多 7,300 天） | 腾讯抓取与快照库分离，历史日线进入 PIT 后无法在行情/K 线页查看 |
| **增量数据同步** | L1—L2 | `zhitu_online.py:124-135` 支持按日期并集增量合并，但**仅当 `provider_code is None`（硬编码 `000001.SZ`）时才传入 `existing`**（`worker.py:331-339`） | 对任何非 `000001.SZ` 股票，每次同步均覆盖旧 head，无法真正增量合并；PIT 数据集亦不支持增量更新 |
| **按需数据获取** | L2—L3 | `GET /instruments/{id}/realtime` 按需单股拉取智兔实时行情（`app.py:595-619`） | 同步阻塞 API 线程且无短期缓存，且仅限 `zhitu` 已有快照映射的证券 |
| **定时更新** | L2—L3 | `task_schedules.py` 支持 UTC 日/周调度 `online_sync`、`pit_prepare`（上限 50 股）、`news_import` | 仅限 `admin` 派发；按 UTC 日/周触发而非 A 股交易日历收盘后触发 |
| **失败重试** | L0（有意禁用） | 所有外部采集脚本显式禁止自动重试（`No retries or redirects`），`worker.py:322` 对在线同步显式拒绝 `attempt != 1` | 保护免费额度合理，但缺少区分“可重试瞬断（5xx/超时）”与“业务拒绝（401/schema）”的退避策略 |
| **限流控制** | L1 | 仅存在单任务请求总数上限（`online_sync` 最多 2 次；`pit_data.MAX_REQUESTS = 2000`），无每秒 QPS 限流器 | `pit_data.daily()` 仅 `reserve()` 一次，实际翻页循环可能发起 8+ 次请求，计数严重失真 |
| **数据清洗与去重** | L3（严格但脆弱） | `snapshots.py:68-105`、`zhitu_online.py:55-78`、`zhitu_fundamentals.py:71-109`、`public_news.py:194-204` 对 NaN/Inf/OHLC 关系/重复日期/重复报告期严格拒收 | 过于刚性：`volume <= 0` 或 `sf != 0`（停牌日）或轻微成交均价舍入偏差即整窗拒收，导致真实长历史采集易失败 |
| **数据标准化与代码统一** | L2（存在严重断裂） | 存在 **4 套证券标识**：PostgreSQL `instruments.id`（UUID）、`instruments.local_symbol`（6 位裸码 `000001`）、`provider_symbol`（`000001.SZ`）、规范键（`CN:SZ:000001`） | 标识转换混乱直接导致 `fundamental-disclosures` 与 `StockNews` 对全部真实 A 股失效（见下节 P0/P1 缺陷）；`ZHITU_CODE_PATTERN` 排除北交所 `.BJ`；`astock_market._symbol` 将 `920xxx` 误判为 `SH` |
| **交易日历** | L2 | `market_reference.py:77-123` 数据模型设计优良（支持版本化、分段时段、半日、临时休市、带时区瞬时判断），但真实数据仅写入 `kind="observed"`（观测到有 K 线的日期） | 无正式交易所交易日历数据接入，无法区分休市与停牌、无法计算下一交易日 |
| **复权因子** | L1—L2 | `zhitu_online.py` 拉取 `br` 后复权价；`pit_data.py` 从新浪抓 `qfq`/`hfq` 因子序列写入 `manifest.json` | 新浪因子**仅存储、从未使用**；未校验与腾讯原始价同源性；大数组内嵌 `manifest.json` 导致元数据膨胀 |
| **数据质量检测与缺失检测** | L3（快照）/ L1（PIT） | `snapshots.py` + `sync_quality` 表记录 `local-bars-v3` 规则及首个失败行号/字段，支持质量报告下载；PIT 管道无质量表与缺失率报告 | 快照仅报首个错误不报全表统计；无连续交易日缺口检测、异常跳变检测、财报缺失检测 |
| **数据修复及补偿** | L0 | 失败仅保留上一有效快照 head，不提供缺口自动补拉或脏数据修复流程 | 全部依赖人工重跑整个窗口 |
| **数据来源追溯与版本管理** | L3—L4 | 快照与 PIT 均按 `manifest.json` 的 SHA-256 寻址，不可变存储，保存原始响应 SHA-256 与抓取时间；每次读取重算校验和防篡改 | 追溯与防篡改工程质量优秀；不足在于 `.tmp/zhitu-online-captures/` 原始包未纳入备份与留存策略 |
| **本地金融数据仓库** | L1 | 仅按任务/快照零散生成单文件 Parquet，无分区表、无增量合并仓、未引入 DuckDB，读取全部 `to_pylist()` 加载至 Python 列表 | 面对全市场多年数据（数千万行）时内存与查询性能不可扩展 |
| **数据授权及调用成本管理** | L2—L3 | `manifest.restrictions` 明确标注 `personal_only`、`scraped_public_unlicensed`、`no_backtest` 等标签，诚实且合规意识强 | 缺少 API 每日/每月数据调用配额统计面板；`POST /pit-datasets` 绕过工作区智兔授权检查（`sample_access`） |

---

## 四、阶段 2 发现的关键源码缺陷清单（带精确证据）

### 缺陷 DC-01（P0 — 严重架构/可靠性缺陷）：`pit_prepare` 在数据库事务与行锁内执行长达数分钟的网络采集与 Baostock 子进程，超过 30 秒必触发租约过期崩溃
- **源码证据**：
  - `platform/backend/worker.py:175-185`：
    ```python
    with engine.begin() as db:
        tasks.finish(db, task, attempt, token,
                     publish=lambda: pit_data.result(db, task, params.codes, params.start_date, params.end_date))
    ```
  - `platform/backend/tasks.py:145-160`：`tasks.finish()` 先执行 `SELECT ... FOR UPDATE OF t` 锁住任务行，再调用 `publish()`，最后检查 `if not live(db, task, attempt, token): raise TimeoutError("Lease expired while publishing")`。
  - `platform/backend/tasks.py:98`：任务租约固定为 `interval '30 seconds'`。
  - `platform/backend/pit_data.py:241-270` 与 `engines/baostock_process.py:11-50`：整个采集过程（最高 2,000 请求 + 600 秒超时的 Baostock 子进程）**从未调用 `tasks.live(..., renew=True)` 续租**，也**不响应取消信号**。
- **实际影响**：
  1. 任何超过 30 秒的 `pit_prepare` 任务（例如 10 只以上股票或多年窗口），执行完毕后在 `tasks.finish()` 必然因租约过期抛出 `TimeoutError`。
  2. `worker.py:182` 仅捕获 `(ValueError, OSError, SQLAlchemyError)`，**未捕获 `TimeoutError`**，导致 Celery 任务异常崩溃、协调器回收租约后重试至 3 次，**重复向外部数据源发起 3 倍抓取请求且全部白费**。
  3. 采集期间一直持有 PostgreSQL 事务和 `tasks` 行锁，阻塞同任务取消操作并占用数据库连接池。
  4. 之所以历史冒烟未暴露，是因为验收仅测了 **2 只股票**（耗时 < 15 秒）。

### 缺陷 DC-02（P0/P1 — 核心功能实测必失效）：个股详情“财务披露”与“个股资讯”因 `local_symbol` 格式不匹配，对所有真实 A 股永远失效
- **源码证据**：
  - `platform/backend/market_reference.py:144-149`：入库时 `_, exchange, symbol = zhitu_identity("000001.SZ")` 得到 `symbol = "000001"`（无 `.SZ` 后缀），写入 `instruments.local_symbol`，而带后缀的 `"000001.SZ"` 存在 `instrument_aliases.provider_symbol`。
  - **后端 Bug**（`platform/backend/app.py:633` + `stock_research.py:11-16`）：`GET /api/v1/instruments/{id}/fundamental-disclosures` 将 `rows[0]["local_symbol"]`（`"000001"`）传给 `stock_research.fundamental_disclosures()` → `snapshots.zhitu_identity("000001")` 校验正则 `ZHITU_CODE_PATTERN`（要求 `.SH`/`.SZ`）必失败 → 返回 `None` → **接口对全部真实 A 股恒定返回 `reason='NOT_CN_LISTED', items=[]`**。
  - **前端 Bug**（`platform/frontend/src/formal/extra.tsx:387-392, 695`）：`StockNews` 传入 `cnResearchKey(detail.data?.local_symbol)`，正则 `cnSymbolPattern` 同样要求 `.SH`/`.SZ` → **对全部真实 A 股恒定返回 `null`，页面永远提示“非 A 股不显示资讯”**。
  - **对比证据**：同文件 `app.py:603`（`realtime_quote`）正确地从 `row["mappings"]` 中提取 `m["provider_symbol"]`，说明该 Bug 属于疏漏；且 `test_stock_research.py` 单元测试手动伪造了 `'000001.SZ'`、API 测试仅测了合成股 `SYNTH_01`，未能覆盖真实 A 股集成路径。

### 缺陷 DC-03（P1 — 授权与数据源开关绕过）：`POST /api/v1/pit-datasets` 绕过工作区智兔授权检查与数据源停用开关
- **源码证据**：`platform/backend/app.py:1076-1088` 仅校验 `permission='pit.manage'`（`admin` 与 `researcher` 均具备），**未校验 `sample_access(space)`（`QUANTAI_ZHITU_WORKSPACE`），也未检查 `source_settings` 中 `zhitu` 是否被管理员停用**；而同文件的 `POST /api/v1/data-syncs/online`（`app.py:1043-1045`）严格校验了这两项。
- **实际影响**：任意未授权工作区或被管理员禁用外部数据源的工作区中的研究员，仍可通过准备 PIT 数据集消耗智兔 API Token 并触发外部爬取。

### 缺陷 DC-04（P1 — 增量同步逻辑失效）：`zhitu_online` 多股模式覆盖快照而非增量合并
- **源码证据**：`platform/backend/worker.py:331-339` 仅在 `online.provider_code is None`（默认 `000001.SZ`）时读取 `existing = snapshots.head(db, space, 'zhitu')`；`snapshots.py:229` 更是将 `head()` 里的证券名硬编码为 `"CN:SZ:000001"`；`zhitu_online.py:122-123` 在 `provider_code is not None` 时直接跳过合并分支。
- **实际影响**：对除 `000001.SZ` 外的任意 A 股执行在线历史同步，永远无法与历史快照增量合并。

### 缺陷 DC-05（P2 — 代码与预算逻辑缺陷）：`pit_data.prepare` 参数遮蔽、请求数漏计、退市股链路脆弱、捕获文件无留存
- `pit_data.py:241, 252`：内部函数 `def reserve():` 遮蔽形参 `reserve=None`，调用方传入的外部限流回调完全无效。
- `pit_data.py:138`：`daily()` 每股仅记 1 次请求，未计入 `astock_market.tencent_daily()` 按 640 根分页发起的多轮 HTTP 请求。
- `pit_data.py:165-168`：`cwzb` 财务指标写入 `disclosed_at=None`，并未按注释和 restriction 声明从财报 `plrq` 推断披露日期。
- `pit_data.py:260-268`：退市股在 `prepare()` 默认路径下会同步请求智兔财报与 `/hs/instrument/{bare}`，若智兔对退市股返回空列表或异常，将导致整个宇宙的 PIT 准备失败。
- `public_news.py:92-93`：`cninfo()` 每次调用均无缓存拉取全量 `szse_stock.json`；`eastmoney()` 用裸 6 位数字做全文搜索导致高误报；`cls()`/`wallstreetcn()` 关联证券永远为空 `[]`。
- `.tmp/zhitu-online-captures/` 无限累积原始 JSON 响应，既无清理机制，也未纳入 `backup.py` 备份包。
