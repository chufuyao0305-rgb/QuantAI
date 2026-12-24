# QuantAI 产品综合评估 — 执行进度记录

> **最后更新**：阶段 8 全部完成（全套 17 份正式评估文档 + 索引与进度文档均已交付）
> **合规确认**：全程严格只读分析，未修改任何 `platform` 业务代码、迁移、配置或 `references/` 文件，未启动服务，未调用外部付费 API。

---

## 八阶段执行进度总览

| 阶段 | 阶段主题 | 状态 | 核心产出文档 |
| :---: | --- | :---: | --- |
| **阶段 1** | 项目结构、技术架构全景与初步功能清查 | ✅ 已完成 | `01-CURRENT-ARCHITECTURE.md`、`02-FUNCTIONAL-INVENTORY.md`、`README.md` |
| **阶段 2** | 金融数据中心深度评估 & 金融正确性第一部分 | ✅ 已完成 | `03-DATA-CENTER-ASSESSMENT.md`、`10-FINANCIAL-CORRECTNESS.md`（第一部分） |
| **阶段 3** | AI 投研中心专项评估 & TradingAgents 集成深度核查 | ✅ 已完成 | `04-AI-RESEARCH-ASSESSMENT.md` |
| **阶段 4** | 量化研究中心、策略与回测专项评估 & 金融正确性第二部分 | ✅ 已完成 | `05-QUANT-RESEARCH-ASSESSMENT.md`、`06-STRATEGY-BACKTEST-ASSESSMENT.md`、`10-FINANCIAL-CORRECTNESS.md`（全篇完成） |
| **阶段 5** | AI + 量化融合专项评估 & 五大核心业务闭环核查 | ✅ 已完成 | `07-AI-QUANT-INTEGRATION.md`、`08-BUSINESS-WORKFLOW-ASSESSMENT.md` |
| **阶段 6** | 前端页面交互完整性与平台工程基础评估 | ✅ 已完成 | `11-UI-UX-ASSESSMENT.md` |
| **阶段 7** | 9 个本地参考项目定向对标 & 开源复用与许可证红线评估 | ✅ 已完成 | `09-OPEN-SOURCE-BENCHMARK.md`、`13-REUSE-AND-INTEGRATION.md` |
| **阶段 8** | 功能清单校准、问题清单、量化评分卡、路线图、最终结论与摘要 | ✅ 已完成 | `02-FUNCTIONAL-INVENTORY.md`（校准）、`12-GAP-AND-RISK-LIST.md`、`14-MATURITY-SCORECARD.md`、`15-IMPROVEMENT-ROADMAP.md`、`16-FINAL-CONCLUSION.md`、`00-EXECUTIVE-SUMMARY.md` |

---

## 评估核心结论速记

- **阶段 D3：AI 投研双预算账本统一收口（2026-12-24，评分不变）**：①统一工作区预算（`budget_reservations`）与全局实网安全上限（`live_model_calls`）的自然月口径为 `Asia/Shanghai`（`period='calendar_month_asia_shanghai'`，复用 `live_model_budget.spent_this_month`），消除月末 8 小时错月；②`GET /api/v1/budgets` 新增向后兼容的 `unified` 汇总块（`effective_remaining = min(workspace_remaining, global_remaining)` 与 `binding_cap`）；③`research_budgets.reserve_live_call` 与 `worker.run_live` 均支持透传 `input_limit`，联合选股子任务 `joint_evaluate` 全局预占同步改用 `JOINT_INPUT_TOKENS`（32K），使预检、工作区预占、全局预占三处口径完全一致。本地回归 21 项通过（`test_architecture_consolidation.py` 6 passed + 隔离容器 `test_research_admission.py` & `test_model_management.py` 15 passed）。测试站部署验证 `GET /api/v1/budgets` 200：`workspace_limit=5.000000` / `workspace_used=0.129804` / `workspace_remaining=4.870196`，`global_limit=20` / `global_spent=8.160220` / `global_remaining=11.839780`，`effective_remaining=4.870196`、`binding_cap=workspace`。
- **架构收口部署（2026-12-23，评分不变）**：测试站 `upgrade-test.ps1 -Mode all` 已部署通过（冒烟 `/api/v1/health/live` 200、`/` 200；`quantai-test-api` healthy，三容器运行中）。容器内 `QUANTAI_TRADINGAGENTS_DIR` 已指向镜像内 `platform/vendor/tradingagents/locked-14413379`，引擎路径不再依赖 `.tmp`。已收口源码级三项：①联合选股 `candidate_limit` 上限 `5→20`、live 结果接入 `ai_score`/`confidence`/`key_risks` 契约；②回测内核统一为 `CNBacktestKernel`（`pit_backtest` 动量/估值与 `strategy_dsl` 共用 T+1、涨跌停、整手与对账）；③DeepSeek 实时预算由 `research_budgets` 与全局 `live_model_budget` 协同占用/结算/释放。本地测试：`test_architecture_consolidation.py` 等 36 项通过，前端 `typecheck` 通过。**未做实网验证**（联合选股 ai_score 实跑、预算协同并发、回测对账线上复跑均待验），因此相关 `U` 项不计入加分，综合维持 `83.31`。剩余 `.tmp` 引用：`release_bundle.py`、`experiments/m0/*`、部分 README 与历史文档。
- **阶段 D2：统一回测内核线上复跑对账（2026-12-23，评分不变）**：测试站 `pit_lake` 复跑结果：①动量 `close_momentum(window=3)` 默认全区间 `2890` 笔，独立对账 `PASS`（`max_rel=8.99e-8`，`lot_violations=0`，`t1_violations=0`）；②DSL `dsl_rules` 与统一内核部署前的历史运行（`b8a7cca6`）使用相同配置（`2024-01-02 → 2026-12-22`，`universe_size=100`）精确复现：`627` 笔、收益 `-0.4699`、基准 `-0.143531`、费用 `7164.237652`、终值 `53009.9696`、`max_rel=9.05e-10`，证明统一内核未改变既有行为；③估值 `valuation_value(pe_ttm, top_n=20, hold_days=5)`：首次线上 `0` 笔。排查后根因为代码缺陷叠加数据缺口：`load_from_lake` 生成的估值行缺少 `trading` 字段，`valuation_as_of` 因此把全部股票判为不可交易（已修复：读取快照 `tradestatus` 并写入 `trading`，新增回归测试 `test_lake_valuations_carry_trading_status_for_valuation_strategy`）；同时以 baostock 公开数据（仅个人使用）补齐 2024-01-02 至 2026-12-21 共 1,213 个交易日的 PE/PB 快照（`baostock_public`，北交所不在覆盖范围内）。修复后线上复跑：`444` 笔、收益 `+0.048217`、基准 `-0.143531`、费用 `2575.759593`、`max_rel=4.88e-10`、`lot_violations=0`、`t1_violations=0`，对账 `PASS`。该结果只证明引擎机制与对账正确，未做多区间、多参数稳健性检验，不构成投资结论，评分不变。另：估值回测在事务内计算超过 30 秒租约导致 `LEASE_EXHAUSTED`，已改为事务外计算并心跳续租（`worker.py` 的 `renewing()`，回归测试 `test_renewing_extends_lease_during_outside_transaction_compute`）。测试工作区新增策略 `D2-Valuation-PE20` 作为验证记录保留。
- **阶段 D1：AI + 量化融合收口与 10 股 DeepSeek 实网回归（2026-12-23，评分 `83.31 → 83.71`）**：修复实跑预授权上界（`JOINT_INPUT_TOKENS=32768`，20 候选预估从 `42.02 CNY` 降至 `1.39 CNY`）与实跑报告 `actual_amount`（由 `null` 改为按子任务 `usage` 聚合真实花费，并兼容历史 `null` 报告校验）。测试站 10 候选 DeepSeek 实跑（`956fa265`）`10/10` 完成，`estimated=0.696320`、`actual_amount=0.066914 CNY`，与工作区账本（`0.062890 → 0.129804`）和全局账本（`8.093306 → 8.160220`）精确对平至小数点后 6 位；10 股全部返回 `score_source=ai_score`（`38–55` 分）、`confidence`（4 medium / 6 low）与分歧标记（3 divergent / 7 partial），联合排序有效重排（量化第 9 `603002` 升至联合第 1）；历史报告全部保持 `integrity_valid=true`。AI + 量化融合 `78.0 → 82.0`，综合 `83.31 → 83.71 (L4-)`。
- **`.tmp` 引擎依赖彻底收口（2026-12-23，评分不变）**：锁定引擎（Apache-2.0，提交 `14413379`，576 个文件，不含 `node_modules`）已迁入仓库 `platform/vendor/tradingagents/locked-14413379`（`.gitignore` 放行该 `dist/`）；`release_bundle.py`、`deploy/linux/build.sh`、`experiments/m0/verify_engine_build.py`、`verify_tradingagents.mjs` 及 `backend/README.md` 已统一指向 `vendor`（保留 `QUANTAI_TRADINGAGENTS_DIR` 覆盖与旧 `.tmp` 回退）。干净检出仓库现可直接构建镜像。
- **架构收口线上验证（2026-12-23，评分不变）**：线上验证发现并修复一处回归：`aggregate()` 新增的 `score_source` 字段使历史联合选股报告的重算结果与已存 payload 不一致（`JOINT_RESULT_INTEGRITY_FAILED`），现仅在 AI 分路径写入，历史报告重算与存档逐字段一致（`8decadc8`、`60d3706a` 恢复 `integrity_valid=true`）。已实测：离线合同候选池 20、选中 3、全部评估通过；DeepSeek 实跑 `candidate_limit=2` 成功，`score_source=ai_score` 与 `confidence` 正常返回，综合分与 `0.8×量化分+0.2×AI分` 一致，实际花费 `≈0.013 CNY` 已结算进工作区与全局账本；实跑 `candidate_limit=3` 预检被 `BUDGET_EXCEEDED` 拒绝。遗留：`0c4eea8` 之前生成的 `eb0b4a55`、`720f6844` 证据结构已变，按设计判为 `JOINT_SOURCE_CHANGED`，需重跑；实跑报告 `actual_amount` 目前为 `null`；预授权上界按 1,048,576 token 峰值估算，单候选约 2.1 CNY，工作区月限额 5 CNY 下实跑实际上限为 2 个候选。
- **最新实测重评（2026-12-23，AI 投研多智能体 12 次实网回归 + 守卫加强去噪）**：**83.31 / 100（L4-）**（AI 投研 `80.0 → 83.0`，综合较上轮 `+0.45`，较初评基线 `34.30` 累计 `+49.01`；修复 DSML 工具标记泄漏、provider 双重包装、`600009.SH` 符号匹配、并行子代理上限与幻觉守卫去噪，12 次实网 HTTP 200 `12/12`、DSML `0/12`、未来日期 `0/12`、同口径复算守卫通过 `11/12`）。
- **前次实测重评（2026-12-23，联合选股接入 5 年 PIT 湖 + C2 MCP 实网验证）**：**82.86 / 100（L4-）**（AI + 量化融合 `74.0 → 78.0`，综合较上轮 `+0.40`，较初评基线 `34.30` 累计 `+48.56`；测试站 `offline_contract` 与 `deepseek_live` 联合选股任务均 `complete` 且 `integrity_valid=True`；C2 MCP 修复 `open_api.py` 的 `tasks.result` 旧查询后实网返回 200）。
- **上轮实测重评（2026-12-22，阶段 A 验收 + 阶段 B 5 年全市场 Qlib 滚动对账）**：**82.46 / 100（L4-）**（阶段 C 增量 `+0.75`，较初评基线 `34.30` 累计 `+48.16`；阶段 C 落地：C1 湖研究 AI 诊断、C2 只读 MCP 工具、C3 `pit_lake` 通用 DSL 回测。2026-12-23 修正 C3 股票池事后偏差后，同策略重跑收益 `-46.99%`、基准 `-14.35%`、对账通过；初版 `+679%` 不作有效性证据；最高：技术架构与平台工程 `91.0`、金融数据中心 `87.0`、产品交互与业务闭环 `87.0`，当前最大提分空间：AI + 量化融合 `74.0`）。
- **初评历史基线（`fbe7443`）**：**34.3 / 100（L2）**（10 维度严格按任务书权重加权计算；最高：技术架构与平台工程 72.0，最低：AI + 量化融合 7.0）。
- **已登记去重问题总数**：**27 项**（P0 阻断 6 项、P1 核心缺口 11 项、P2 重要完善 6 项、P3 长期演进 4 项）。
- **关键合规红线识别**：核实 `tick-stock-panel` 下 `packages/tivelo-*` 为 `PolyForm-Noncommercial-1.0.0`、`Tivelo Pro` 为闭源商业扩展；核实 `TradingAgents-CN` 的 `app/`/`frontend/`/`core/` 为专有禁商用；均已在复用策略中明确划定红线。
