# M3-A 本机量化训练与预测闭环验收

**最新状态（2026-12-14用户授权Codex修复后）：本机合成探索范围验收通过。** 后端158 passed/1 skipped/2 deselected，正式浏览器9 passed，前端typecheck/build、迁移head→base→head、隔离恢复与Redis故障检查通过。原两轮不通过及修复记录见[M3-A-CODEX-REVIEW](M3-A-CODEX-REVIEW.md)，当前清单见[M3-A-REMAINING](M3-A-REMAINING.md)。历史开发记录保留，不替代本条最新结论。

日期：2026-12-14。范围固定为本机、合成数据、真实 Qlib/LightGBM 训练，不进入 M3-B/M3-C，不接真实行情/模型/资金。

## Codex修复批次（用户授权“你来改吧”）

本批修复消费完整性与时点准入，补齐滚动/分段配置、冻结排名策略回测、报告查看与JSON导出。预测回测按登记模型/预测摘要、预处理摘要、冻结行情摘要及snapshot_version核验后，复用M0 replay_scores逐行核验model/snapshot/feature及available_at；模型内容保留Windows原始换行，避免文件摘要与登记摘要漂移。训练保存输入行情/manifest、每窗分段/尝试/测试用途，回测不再按种子重新生成行情。

新增026_factor_manifest保存数据集固定因子定义（表达式/窗口/来源/可得时点）；因子版本入训练配置与lineage。仍是固定因子集v1，无无界搜索或任意表达式执行。模型seed与数据seed分别记录；训练重放核验模型、预测、曲线、持仓及预处理。原有历史结果不重写；缺少冻结输入的旧训练记录可读，但其预测消费会明确失败，需重新训练。

新增/扩展验证：test_trainings覆盖平台独立对账、预测篡改/缺失/错误来源/未来可得时间、研究员回测取消、跨空间、幂等冲突、运行中train取消/失效租约与迟到结果拒绝发布、真实子进程超时/清理。training_guard_checks在量化环境中注入错误splitter和标签可得日期，证明fit前拒绝，并用真实Qlib/LightGBM与sklearn验证训练段fit。浏览器M3-A场景扩展为实际回测报告/导出、中英文切换、滚动两窗口与刷新持久化。

迁移/回滚：隔离验收使用head→base→head，未升级常驻库。实际启用前须备份数据库与artifact并执行alembic upgrade head。026的downgrade仅删除新增factor_spec列；025/024遇已有对应任务仍拒绝破坏历史的降级，需恢复升级前备份。

最终命令与结果：

- `backend/check.ps1 -SyntheticOnly -ApiOnly`退出0：158 passed/1 skipped/2 deselected（217.88s）；迁移至026及完整升降级通过；43表/2534行/2个文件的隔离恢复与应用读取、Redis中断/outbox重放通过。恢复仅为小样本本机演练，不是生产RPO/RTO证据。
- `backend/check.ps1 -SyntheticOnly -BrowserOnly`退出0：正式浏览器9 passed（2.1m），含新增M3-A真实闭环与滚动训练；真实进程heartbeat stopped检查通过。
- frontend `npm run typecheck`、`npm run build`退出0（最终build16.81s）。`training_guard_checks.py`在量化环境3项检查通过；已作为test_trainings的一项纳入阶段回归。

本地证据：`.tmp/m3a-codex-final-verification.json`保存命令、结果和代码/依赖锁SHA256；`.tmp/m1-check-ac68bb0fe91f445c8b2fb2e732e2c006-backup/`为本轮隔离备份，旁边`-recovery.json`保存恢复核对结果。不提交其中的环境或备份数据。

最终只读清理复核通过：8191/5191无监听，本轮API进程已退出，API与浏览器两套临时Redis/PostgreSQL容器均已移除。

## 固定目标达成（首轮开发交付口径，历史）

按 CLAUDE-M3-A-HANDOFF.md 的 6 项，在现有合成边界内打通「版本化数据集/因子 → 训练/验证/测试 → 模型登记 → 版本化预测 → 策略 → Qlib 回测 → 可追溯报告」：

| 项 | 实现 | 证据入口 |
| --- | --- | --- |
| 1 数据集和因子版本 | `datasets` 表 + `backend/datasets.py`：不可变合成多证券数据集（证券数 3—20、会话 20—120、seed），字段/单位/限制固化 | test_trainings::test_dataset_crud_and_permissions |
| 2 训练准入和实验 | `trainings.submit`：冻结 train/valid/test 边界、参数与 seed；提交前拒绝重叠/无序/越界段；引擎内 purge 跨界标签 | test_trainings::test_training_admission_rejects_invalid_segments |
| 3 独立 Worker 训练 | `engines/train_local.py`（Qlib 环境）+ `train_process.py`（租约/超时/取消边界），复用 M0 LightGBM 路径，两次重跑一致 | test_trainings::test_training_run_and_registration |
| 4 模型登记与预测 | `models`/`predictions` 表：模型绑定 lineage（快照/因子/参数/seed），预测绑定模型与 as_of，sha256 校验，测试标签不进推理 | 同上 + /models /predictions |
| 5 预测驱动回测 | 训练内 `replay_scores` 用冻结预测经 Qlib 回测（保留可得时点、下一会话成交、无前视），两次重跑一致 | 同上（replay_runs=2、fills>0） |
| 6 正式双语页面 | Datasets/Trainings/RegisteredModels（含加载/空/失败/权限/结果弹窗） | 前端 typecheck/build |

## 改动清单

新增：`backend/migrations/versions/024_m3a_training.py`、`backend/datasets.py`、`backend/trainings.py`、`backend/engines/train_local.py`、`backend/engines/train_process.py`、`backend/test_trainings.py`、`frontend/src/identity/Datasets.tsx`、`Trainings.tsx`、`RegisteredModels.tsx`。

修改：`backend/worker.py`（train 分支）、`backend/app.py`（datasets/trainings/models/predictions 路由 + 导入）、`frontend/src/identity/main.tsx`（接线与 i18n）。

## 迁移与回滚

- 024_m3a_training：up 建 datasets/trainings/models/predictions、tasks 增 train 操作、新增 datasets.*/trainings.submit/ml_models.read/ml_predictions.read 权限；down 在有 train 任务时拒绝（RAISE），否则删表/权限并还原操作约束。升降级实测通过（024↔023）。

## 测试入口与证据

- 针对性：`python -m pytest test_trainings.py` → 3 passed（含真实 Qlib 子进程训练 29.07s）。
- 全量隔离后端回归：`python -m pytest ... test_trainings.py`（合成，排除个人样本/在线探针）→ **134 passed、1 skipped、2 deselected**（93.41s）。
- 迁移升降级：`alembic upgrade head` / `downgrade 023` / `upgrade head` 通过。
- 前端：`tsc --noEmit` 与 `vite build` 通过。
- 未访问外部模型/真实行情，未操作常驻库；临时容器已清理。

## 首轮未完成项（历史，已由本批闭环）

1. 滚动窗口流程未实现，仅固定配置单次实验。
2. 「已登记预测 → 独立回测 run」未做，预测驱动回测目前内嵌在训练里。
3. 平台级现金/持仓权益独立核对断言缺失（依赖 M0 引擎内部对账，未在平台测试单独复核）。
4. train 的取消/过期租约/模型与预测 artifact 损坏专项未单独覆盖（复用通用任务机制，但无专门失败用例）。
5. 引擎级泄漏（跨界标签 purge）的失败用例由 M0 引擎保证，平台级未注入专门测试。

## 边界

本阶段为合成数据上的确定性训练/预测/回测闭环，分数是排序用回归输出，非收益概率、非投资有效性证据；strict 仍不可用（缺 PIT/历史成分/市场规则）。真实数据训练、外部模型、生产部署不在本阶段。

## 第二轮修复（回应 Codex 首轮不通过，2026-12-14）

以下为第二轮历史记录，当前状态以本文顶部Codex修复后验收为准。

P1/P2 全部修复：训练参数传入引擎并用实际 num_iterations 校验（之前用 M0 全局 MODEL，num_boost_round 被忽略）；前端训练页稳定生成并传 Idempotency-Key；新增 POST /trainings/{id}/cancel（trainings.submit，研究员可取消本人排队训练）；分段校验类型检查先于顺序比较（null 返回 422）；check.ps1 纳入 test_trainings.py。

原定剩余项补齐：滚动窗口（rolling=window_size/step/num_windows，多窗口各注册模型与预测，models.training_task_id 去唯一约束）；独立预测回测（025_prediction_backtests + predict_backtest 操作 + Qlib 引擎复用冻结预测）；读取完整性（models/predictions 读取按窗口重算摘要，篡改 409）；lineage 冻结依赖锁/适配器/包版本/Python。

新增回归：test_trainings 由 3 增到 9（参数生效、研究员取消、分段类型 422、滚动窗口、独立预测回测、模型篡改 409 等）。全量隔离后端 **150 passed、1 skipped、2 deselected**（135.6s），迁移 025↔024 升降级通过，前端 typecheck/构建通过。遗留测试 API（PID 44540，uvicorn --port 8191）已核对归属后停止，端口已释放。

仍不勾选：平台级现金/权益独立核对断言、train 运行中取消/过期租约、引擎级泄漏注入、完整浏览器场景（见 M3-A-REMAINING）。
