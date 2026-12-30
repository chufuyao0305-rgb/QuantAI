# 量化研究中心第六阶段实施报告

日期：2026-12-30（Asia/Shanghai）。范围仅第六阶段。正式环境未部署，常驻数据库与原始归档未改。

## 1. 任务状态

| 编号 | 状态 | 结论 |
|---|---|---|
| 研究档案 | 已完成 | 档案关联假设、数据版本、因子、训练任务、模型、预测、回测和评审。结论可沿证据链回到原始数据集 |
| 策略评审 | 已完成 | 草稿、待评审、通过、驳回、归档。规则 `quant-review-v1` 可解释、可版本化。核验失败或样本外证据不足时阻断通过。具体绩效阈值待用户确认，当前只记录观测值 |
| 模拟交易准入 | 已完成 | 仅已通过评审的冻结预测版本可进入真实 PIT 模拟账户。确认、暂停、撤销、恢复留痕。合成账户与真实资金连接被拒绝 |

第六阶段完成条件已满足：三项 P2 均有迁移、接口、正式页和实际通过证据。未发明未确认的绩效门槛。

## 2. 改动、接口、迁移与兼容

新增：

- `backend/migrations/versions/074_quant_phase6.py`
- `backend/review_rules.py`、`backend/research_archive.py`、`backend/strategy_review.py`、`backend/paper_admission.py`
- `backend/test_quant_phase6.py`
- `frontend/src/formal/features/quant/archives.tsx`
- `frontend/identity-tests/quant-phase6.spec.ts`

主要修改：`strategy_deployments.py`、`routers/quant_routes.py`、`check.ps1`、正式页路由/导航/研究工作台、`messages` 以外的 i18n 导航词条。

接口变化：

- `GET /api/v1/quant-review-rules`
- `GET/POST /api/v1/quant-archives`，`GET /api/v1/quant-archives/{id}`，`GET /api/v1/quant-archives/{id}/trace`
- `GET/POST /api/v1/quant-reviews`，`POST /api/v1/quant-reviews/{id}/transition`
- `GET/POST /api/v1/paper-admissions`，`POST /api/v1/paper-admissions/{id}/action`
- 预测型策略部署与运行要求该冻结版本对目标模拟账户存在有效准入。原有 DSL / 动量 / 估值部署路径保持不变。
- 预测型策略可在准入后按冻结分数对模拟账户下单。系统不连接真实资金或经纪商。

迁移：head 为 `074_quant_phase6`，基于 `073_quant_phase4`。新增档案、评审事件、准入事件表。回滚：`alembic downgrade 073_quant_phase4`。临时库已执行 `074 → 073 → 074`。

兼容性：既有 `model_reviews` 阶段机保留。历史训练、预测、回测记录不改写。旧策略部署不要求回填准入。无法核验的数据在评级时重新核验，不覆盖原始行情。

未改与第六阶段无关的 AI 研究、选股等未提交文件。

## 3. 真实数据与口径

| 用途 | 来源 | 覆盖 | 核验 |
|---|---|---|---|
| 训练、回测与档案 | 既有真实日线归档 `real_daily_bars.json`，5 只证券 | 训练窗口 60 个交易日 | 沿用第四阶段来源核验与质量就绪 |
| 模拟账户 | 同一真实 PIT 数据集构建的模拟账户 | 与训练宇宙一致 | 准入拒绝 `synthetic=true` 账户 |
| 真实湖回归 | 已授权 TDX 日线包 | `platform/.tmp/phase4-real-lake`，330 个交易日 | 只读临时湖，未写入常驻湖 |

评级阻断项：来源未核验、质量未就绪、最终样本外未封存或缺少测试行、缺少成功回测、冻结哈希不一致、非模拟账户。Rank IC、超额收益、信息比率只作为观测值公开，`numeric_gates.applied=false`，状态为 `pending_user_confirmation`。

## 4. 测试命令与结果

隔离环境：临时 PostgreSQL `qa_test`、临时 Redis、临时制品目录。数据库连接只指向临时实例。

后端验收（含真实湖、第四/五阶段与部署回归）：

```text
pytest -q -rs --tb=short
  test_quant_phase6.py test_quant_phase5.py test_quant_phase4.py test_factor_eval.py test_trainings.py
  test_quant_workspace.py test_quant_phase3.py test_pit_quant_loop.py
  test_joint_lake_research.py test_lake_research.py
  test_stage_g_quant_and_fundamentals.py::test_factor_decay_monitor_detects_statuses
  test_stage_h_combo_and_pit_factors.py::test_pit_fundamental_factors_without_disclosed_data
  test_stage_h_combo_and_pit_factors.py::test_real_filings_do_not_leak_before_disclosure
  test_m3b.py::test_real_prediction_versions_comparable_reports_and_evidence_failure
  test_pit_backtest.py test_pit_data.py test_gap13_strategy_deployments.py
```

结果：`87 passed, 1 warning in 524.09s`，退出码 0。失败 0，跳过 0。`test_quant_phase6.py` 收集 4 项并全部通过。

前端：

- `npm.cmd run typecheck` 退出码 0
- `npm.cmd run build` 退出码 0

浏览器（隔离 HTTPS 5191，真实 PIT，干净临时库）：

```text
playwright test --config=playwright.identity.ts --grep "M3-A independent|Phase 4 dataset quality|Phase 5 multi-benchmark|Phase 6 archives"
```

结果：`4 passed (3.3m)`。Phase 6 用例覆盖档案追溯、评审状态、绩效阈值待确认提示，以及模拟准入确认/暂停/恢复/撤销。

验证类别：

- 离线规则验证：规则版本、阻断项、未确认数值门槛
- 实际引擎运行：训练、预测回测、准入后模拟部署运行
- 浏览器验证：正式量化档案页
- 正式环境验证：未做，也未宣称上线

## 5. 遗留问题

- 具体 Rank IC、超额收益、信息比率等绩效阈值仍待用户确认，当前不作为通过或驳回门槛。
- 第四、五阶段已披露的引擎差异、价格指数口径和小样本限制仍然有效。
- 既有模型评审阶段（训练/评审/候选/模拟观察）继续保留，与第六阶段策略评审状态机并行。
- 预测型模拟运行按冻结分数取 top-k，不单独复现回测中的 n_drop 路径。
- 工作区仍保留与本阶段无关的未提交改动，本次未覆盖。

## 6. 回滚

`alembic downgrade 073_quant_phase4` 删除第六阶段表。去掉档案、评审、准入模块与页面对应入口后，既有研究与 DSL 模拟部署可继续使用。
