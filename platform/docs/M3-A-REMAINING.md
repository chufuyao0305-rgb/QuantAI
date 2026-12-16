# M3-A 剩余项清单

本清单只列 M3-A 未闭环或未覆盖的项，不扩大范围、不进入 M3-B/M3-C。

**最新状态：2026-12-14用户授权Codex修复后，本清单全部闭环；仅限本机合成探索范围。** 最终后端158 passed/1 skipped/2 deselected，正式浏览器9 passed，迁移/恢复/Redis故障检查通过。首轮及第二轮不通过记录保留在M3-A-CODEX-REVIEW；以下勾选对应本批真实验证。

## 已闭环（Codex 首轮 P1/P2 + 原定剩余项，2026-12-14 第二轮修复）

- [x] 训练参数实际生效：params 传入引擎并用实际 num_iterations 校验（test_training_params_take_effect）。
- [x] 页面幂等键：Trainings 提交稳定生成并传入 Idempotency-Key。
- [x] 研究员取消训练：POST /trainings/{id}/cancel（trainings.submit 权限，所有者/工作区约束）。
- [x] 分段输入校验：类型校验先于顺序比较，null/非整数返回 422。
- [x] 验收入口：check.ps1 纳入 test_trainings.py。
- [x] 滚动窗口：trainings 接受 rolling(window_size/step/num_windows)，多窗口各注册模型与预测（test_rolling_window_training）。
- [x] 独立预测回测：prediction_backtests 表 + predict_backtest 操作 + Qlib 引擎复用冻结预测（test_prediction_backtest_run）。
- [x] 读取完整性：models/predictions 读取时按窗口重算并核对摘要，篡改返回 409（test_model_integrity_failure_on_tamper）。
- [x] lineage 环境冻结：dependency_lock_sha256、adapter_sha256、包版本与 Python 版本入 lineage。

## 第二轮遗留项（本批已闭环）

第二轮Codex独立复验新增阻断（2026-12-14）：

- [x] 独立预测回测消费时核对预测、模型、预处理与冻结行情摘要。`test_prediction_consumer_rejects_corrupt_and_missing_evidence`验证篡改/缺失失败且无成功结果。
- [x] 独立预测回测复用M0逐行来源/可得时间准入。`test_prediction_engine_rejects_future_availability_and_lineage`实际引擎拒绝2099年可得时间和错误snapshot/model/feature来源。
- [x] 正式页面补固定分段编辑、滚动配置、冻结预测排名策略→独立回测→报告查看/导出；M3-A浏览器实际执行并覆盖中英文与刷新持久化。

原第二轮的读取/消费完整性缺口已由失败用例补齐；训练输入行情与manifest持久化，不再按seed重新生成独立回测行情。026迁移保存不可变因子定义及版本。

1. [x] 平台级现金/持仓权益独立对账：`test_prediction_backtest_run`从平台报告的冻结行情和成交逐日重算现金/持仓/权益/费用（1e-8），并核对新run重跑一致。
2. [x] train运行中取消/过期租约：真实子进程停止、无模型/预测登记、无成功结果；迟到结果在发布前被栅栏拒绝。另测超时与无效租约不启动子进程。
3. [x] 引擎级泄漏注入：量化环境`training_guard_checks.py`注入未purge边界标签与虚假label_dates，fit前拒绝；真实Qlib/LightGBM及sklearn验证仅fit训练段（3项检查通过）。
4. [x] 完整正式浏览器9 passed，含实际训练→预测→独立回测→报告导出、双语、两窗口滚动训练与刷新登记。

状态：本清单无剩余阻断。真实行情训练/模型有效性、strict、生产部署不在本批通过范围；不进入M3-B/M3-C。常驻库未升级，启用前按M3-A-CLOSEOUT备份并迁移至026。
