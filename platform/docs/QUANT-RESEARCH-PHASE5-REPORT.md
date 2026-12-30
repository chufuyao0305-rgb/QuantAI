# 量化研究中心第五阶段实施报告

日期：2026-12-30（Asia/Shanghai）。范围仅第五阶段。第六阶段未实施。正式环境未部署，常驻数据库与原始归档未改。

## 1. 任务状态

| 编号 | 状态 | 结论 |
|---|---|---|
| 多基准 | 已完成 | 报告同时给出股票池等权、沪深 300、中证 500、中证 1000、上证指数。指数为价格指数，缺失不补零 |
| 绩效评价 | 已完成 | 公开超额收益、信息比率、跟踪误差、最大回撤恢复时间、换手与成本占比公式。真实窗口独立复算一致 |
| 稳健性 | 已完成 | 滚动样本外、沪深 300 市场环境、沪/深股票池、成本与参数压力均只改评价切片或研究假设，并记录全部试验 |
| 防止过拟合 | 已完成 | 训练段筛选、验证段选参、测试段封存。报告样本规模、跨段标签剔除、Rank IC 衰减和试验次数。禁止按最终测试结果调参 |

第五阶段完成条件已满足：四项 P1 均有代码、正式页展示和实际通过证据。第六阶段未开始。

## 2. 改动、接口、迁移与兼容

新增：

- `backend/benchmark_library.py`、`backend/performance_eval.py`、`backend/robustness_eval.py`、`backend/overfit_guard.py`
- `backend/fixtures/real_index_benchmarks.json`
- `backend/test_quant_phase5.py`
- `frontend/identity-tests/quant-phase5.spec.ts`

主要修改：`prediction_backtests.py`、`versioned_runs.py`、`trainings.py`、`engines/train_local.py`、`check.ps1`、正式页 `models.tsx` / `experiments.tsx`、`messages.ts`。

接口变化：

- 直接预测回测与策略版本回测结果增加 `evaluation`、`robustness`。默认执行基准仍为 `equal_weight_universe_close_to_close`。
- 训练结果增加 `overfit_guard`，窗口增加训练/验证 Rank IC。
- 版本回测 `standard_metrics.values` 增加超额收益、跟踪误差、信息比率、回撤恢复时间和成本占比。原有 `relative_return` 口径保持不变。

迁移：无。Alembic head 仍为 `073_quant_phase4`。历史报告缺少新字段时页面按原字段展示。回滚即去掉本次计算模块与页面字段，不改库结构。

兼容性：旧报告可继续读取。新报告在原订单、净值、默认等权基准之外附加多基准与稳健性结果。版本重放仍先核验规则与日历版本。

## 3. 真实数据与口径

| 用途 | 来源 | 覆盖 | 核验 |
|---|---|---|---|
| 指数基准 | 腾讯公开日线 `newfqkline`，a-stock-data 已授权爬取范围 | `000300.SH` / `000905.SH` / `000852.SH` / `000001.SH`，2024-06-28 至 2024-12-31，各 126 个交易日 | 归档内容摘要 `8f240ea6ff5d4c1afcc4e944db76009a58ab179d7415ec5397ff29443f338c27`；文件 SHA-256 `005d15d7a677804dc1553893c9958dfbef2de4f05e703595a012ecf33aef952d` |
| 股票池与回测 | 既有真实日线归档 `real_daily_bars.json`，5 只证券，2024-07-01 至 2024-12-31 | 与第四阶段相同 | 沿用第四阶段归档摘要核验 |
| 真实湖回归 | 已授权 TDX 日线包 | `platform/.tmp/phase4-real-lake`，330 个交易日 | 只读临时湖，未写入常驻湖 |

口径说明：

- 沪深 300、中证 500、中证 1000、上证指数均为**价格指数**，不是全收益指数。归档标注 `price_index_not_total_return`。
- 股票池等权为冻结宇宙收盘到收盘等权收益。
- 对齐需要评价首日前一交易日收盘。缺失会话标记 `BENCHMARK_SESSION_MISSING`，相对指标为空，不用零收益替代。
- 股票归档从 2024-07-01 开始，该日等权基准因缺少前收而不可计算；指数归档额外收录 2024-06-28，供指数对齐使用。
- 采集时 baostock 返回 `10002007` 网络失败，改用同属已授权范围的腾讯日线，未改用未授权接口。
- 限制：`scraped_public_unlicensed`、`personal_only`。不用于分发或商业用途。

绩效公式（会话频率，年化 252，样本标准差 ddof=1）：

- 超额收益 = 策略累计收益 − 基准累计收益
- 跟踪误差 = stdev(策略会话收益 − 基准会话收益) × sqrt(252)
- 信息比率 = mean(主动收益) / stdev(主动收益) × sqrt(252)
- 最大回撤恢复时间 = 最大回撤谷底回到前高所需会话数；未恢复则为空，原因 `DRAWDOWN_NOT_RECOVERED`
- 成本占比 = 总费用 / 成交名义金额；无成交则为空

稳健性：滚动窗口、沪深 300 近 20 日涨跌分组、沪/深股票池、佣金假设加倍、独立 top-k 排序回放。行情与冻结成交不被改写。参数压力是独立复算，不替换 Qlib 主结果。

防过拟合：特征筛选仅用首个训练段并剔除跨段标签；选参仅用验证 Rank IC；测试段只评估。训练结果记录样本行数、训练到测试 Rank IC 差值和试验次数。

## 4. 测试命令与结果

隔离环境：临时 PostgreSQL `qa_test`、临时 Redis、临时制品目录。数据库连接只指向临时实例。

后端验收（含真实湖与第四阶段回归）：

```text
pytest -q -rs --tb=short
  test_quant_phase5.py test_quant_phase4.py test_factor_eval.py test_trainings.py
  test_quant_workspace.py test_quant_phase3.py test_pit_quant_loop.py
  test_joint_lake_research.py test_lake_research.py
  test_stage_g_quant_and_fundamentals.py::test_factor_decay_monitor_detects_statuses
  test_stage_h_combo_and_pit_factors.py::test_pit_fundamental_factors_without_disclosed_data
  test_stage_h_combo_and_pit_factors.py::test_real_filings_do_not_leak_before_disclosure
  test_m3b.py::test_real_prediction_versions_comparable_reports_and_evidence_failure
  test_pit_backtest.py test_pit_data.py
```

结果：`82 passed, 1 warning in 572.26s`，退出码 0。失败 0，跳过 0。`test_quant_phase5.py` 收集 7 项并全部通过。

前端：

- `npm.cmd run typecheck` 退出码 0
- `npm.cmd run build` 退出码 0

浏览器（隔离 HTTPS 5191，真实 PIT，干净临时库）：

```text
playwright test --config=playwright.identity.ts --grep "M3-A independent|Phase 4 dataset quality|Phase 5 multi-benchmark"
```

结果：`3 passed (2.2m)`。Phase 5 用例覆盖训练页防过拟合封存，以及回测报告中的多基准、超额收益、信息比率、跟踪误差和稳健性试验次数。

验证类别：

- 离线归档验证：指数摘要、覆盖区间、缺失不补零、独立复算
- 实际引擎运行：训练、直接预测回测、策略版本回测、真实湖滚动回测
- 浏览器验证：正式量化页
- 正式环境验证：未做，也未宣称上线

## 5. 遗留问题

- 第四阶段已披露的引擎差异仍在：Qlib 预测链路使用统一 `limit_threshold=0.095` 与开平仓成本 0.0005/0.0015；独立账本使用共享佣金、印花税和过户费。
- 指数基准是价格指数。全收益序列本次没有可追溯归档，报告已标明口径。
- 参数压力测试是冻结分数上的独立排序回放，成交路径与 Qlib 主回测不必逐笔相同。
- 小样本 5 只股票只用于基础回归，不代表全市场或多周期表现。
- 第六阶段研究档案、策略评审和模拟交易准入未实施。
