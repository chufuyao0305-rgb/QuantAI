# 13 — 开源项目复用、集成策略与许可证合规边界

> **分析阶段**：阶段 7（基于本地 9 个参考项目源码与 LICENSE 的工程落地指导）
> **核心原则**：严守许可证红线，优先“复用成熟依赖包 / 借鉴架构模式 / 按 MIT 或 Apache-2.0 适配集成”，杜绝无序复制粘贴或引入非商用/闭源依赖污染 QuantAI 商业底座。

---

## 一、9 个参考项目“复用方式与红线”决策表

| 项目 | 许可证 | 推荐动作 | 允许的集成方式 | 明确禁止事项（红线） |
| --- | --- | --- | --- | --- |
| **`qlib`** | MIT | **深度集成（作为量化 ML 内核）** | 作为正式 Python 依赖安装至后端运行环境（脱离 `experiments/m0` 耦合）；调用其 `dump_bin`、Alpha158/360 表达式引擎、模型家族、IC 评估与组合回测 | 禁止继续通过 `sys.path` 引用 `experiments/m0` 或硬编码 Windows `.venv-m0-qlib` 路径 |
| **`TradingAgents`** | Apache-2.0 | **深度集成（激活真实多 Agent）** | 保留 `TradingAgents` Node 引擎（或将其 Prompt/Skill/Loop 架构封装为常驻微服务/CLI），真正注入 QuantAI 只读数据工具、多专家 Agent 与 Skill 目录 | 禁止继续传入 `providers:{} / catalog:{agents:[],skills:[]}` 空壳化调用 |
| **`OpenBB`** | Apache-2.0 | **架构借鉴 + 可选数据网关参考** | 借鉴其 `Provider → Fetcher(TET: Transform-Extract-Transform) → Standard Model` 分层契约与 MCP/REST 暴露模式；未来扩港美股时可选接 ODP | 不建议把整个 OpenBB 庞大依赖树直接塞进 QuantAI 核心后端 |
| **`daily_stock_analysis`** | MIT | **模块化借鉴/复用** | 按 MIT 协议复用或改写：① 多源行情回退调度器思路；② 企微/飞书/邮件/Telegram/Slack 通知渠道适配器（`src/notification_sender/`）；③ AI 报告结构化“决策仪表盘”与护栏校验（`phase_decision_guardrail.py`） | 保留 MIT 版权声明；将其“买卖点位建议”裁剪为符合 QuantAI 合规要求的“研究情景/关键价位观测” |
| **`a-stock-data`** | Apache-2.0（仅代码） | **工程参考（A 股源适配与避坑库）** | 参考其 37 个 A 股源的端点封装、防封限流、主备源切换、前/后复权因子计算、深交所交易日历、停复牌/ST/上市退市日抓取逻辑与常见坑点（如科创板成交量单位） | **严禁把爬取源包装为“已获商用再分发授权的数据”**；须在 QuantAI 数据源管理页明确标示合规级别 |
| **`global-stock-data`** | Apache-2.0（仅代码） | **治理模型借鉴 + 未来港美股储备** | 直接采用其 **S/B/C/D/Excluded 数据源合规分级表** 升级 QuantAI 的 `source_compliance.py`；未来拓展美股/宏观时优先集成其中 Tier-S 官方源（SEC EDGAR / Fed / BLS / BIS / ECB） | 不得将 Tier-C/D 源（如 Yahoo/Nasdaq）作为商用再分发数据层 |
| **`akshare`** | MIT（仅库代码） | **可选研究级数据源插件** | 作为“非商用研究/开发补充数据源”插件（需管理员显式开启并勾选免责条款），补齐龙虎榜、宏观、板块成分等接口 | 禁止作为生产商用唯一主数据源（上游接口变动频繁且无商业数据授权） |
| **`tick-stock-panel`** | 宿主 **MIT**；`packages/tivelo-*` **PolyForm-Noncommercial**；`Tivelo Pro` **闭源商业** | **仅限架构借鉴 + MIT 宿主参考** | ① 借鉴 **Polars + DuckDB + Parquet** 高性能本地行情与因子计算架构；② 参考 `backend/app/`（MIT）中的 A 股涨跌停规则、SSE 实时任务推送、MCP/OpenAPI Token 网关、参数网格共享面板加速思路；③ 参考前端看板/策略/回测/概念板块交互布局 | **绝对红线**：严禁引入/打包 `tivelo-contracts`、`tivelo-data`、`tivelo-extensions`、`tivelo-market-cn`、`tivelo-backtest` 及 `Tivelo Pro`！QuantAI 必须基于 MIT/自研代码构建独立可商用的数据与回测引擎 |
| **`TradingAgents-CN`** | `tradingagents/` **Apache-2.0**；`app/`、`frontend/`、`core/` **专有禁商用** | **仅限概念参考（极低代码复用）** | 仅可参考其 A 股分析师角色设计（大盘/板块/基本面/新闻）、分厂商 LLM 限速思路（`tradingagents/graph/trading_graph.py:44-78`）与中文金融 Prompt 经验 | **绝对红线**：严禁复制或参考实现 `app/`、`frontend/`、`core/` 任何专有代码；不要直接导入 `tradingagents/`（因其内部耦合了专有的 `app.*` 模块） |

---

## 二、QuantAI 分层集成蓝图（不破坏现有治理底座）

```
QuantAI 现有企业级底座（保留：PostgreSQL RBAC / 审计 / 任务中心 / 幂等与乐观锁 / 备份演练）
 ├── 1. 金融数据中心升级层
 │    ├── Provider 统一契约（借鉴 OpenBB）+ 合规分级 S/B/C/D（借鉴 global-stock-data）
 │    ├── A 股多源主备适配（智兔商用主源 + 参考 a-stock-data 的交易日历/复权/ST/停复牌/财报补全 + 可选 Tushare/AKShare 插件）
 │    └── 高性能列式存储与查询（引入 DuckDB + Polars 读写分层 Parquet，借鉴 tick-stock-panel MIT 思路）
 ├── 2. 统一 A 股专业回测与模拟撮合层（完全自研 MIT/专有安全，不碰 Tivelo）
 │    ├── 统一引擎：合并 backtests.py / pit_backtest.py，支持前复权/动态复权、100 股/手、T+1、分板块涨跌停、印花税/佣金/滑点、停牌沿用估值
 │    └── 复用现有 paper.py 高质量账本引擎，解除 SYNTH_* 硬编码并接入真实 A 股日线/实时价与策略自动信号
 ├── 3. 量化 ML 与因子研究层
 │    └── 正式集成 Qlib（MIT）：PIT Parquet → Qlib bin 自动导出 + Alpha158 因子库 + IC/IR 检验 + 多模型训练与评估
 ├── 4. 真多智能体 AI + 量化融合层
 │    ├── 激活原版 TradingAgents（Apache-2.0）多专家 Agent + Skill 目录
 │    ├── 暴露 QuantAI 只读研究工具（MCP/Tool：行情/财报/公告/因子评分/模型预测/回测结果/组合风险，借鉴 tick-stock-panel/OpenBB）
 │    └── 结构化联合研报 + AI/量化分歧显式呈现 + 程序化数值核验护栏（借鉴 daily_stock_analysis）
 └── 5. 监控与外部通知层
      └── 复用/改写 daily_stock_analysis（MIT）企微/飞书/邮件/Webhook 适配器 + SSE 前端实时推送
```
