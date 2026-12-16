# Codex 对 Claude M3-A 的独立验收

## 最新状态：用户授权Codex修复后回归通过（2026-12-14）

本条为Codex实施修复后的回归结论，不将其称为第三方独立审查。两轮原始审查事实保留在下文。

第二轮全部阻断及原清单已闭环：预测消费核对模型/预测/预处理/冻结行情摘要，复用M0逐行来源与available_at检查；Windows模型原始CRLF保留，登记摘要与预测引用一致；026冻结因子定义；页面提供分段/滚动、冻结排名策略回测、报告及导出。真实失败注入覆盖篡改/缺失/未来可得时间/错误来源、训练取消/失效租约/迟到发布、跨段标签与训练段fit；平台独立重算现金/持仓/权益/费用，容差1e-8。

最终`backend/check.ps1 -SyntheticOnly -ApiOnly`退出0（158 passed/1 skipped/2 deselected，217.88s），完整正式`-BrowserOnly`退出0（9 passed，2.1m）；迁移head→base→head、43表恢复/应用读取、Redis中断重放、前端typecheck/build通过。新增M3-A浏览器实际执行训练→预测→独立回测→报告导出、双语及两窗口滚动/刷新持久化。初轮修复回归中的预处理样本导致常数模型，保留fit断言并改为单特征偏移后通过，未放宽模型覆盖校验。详细实现/回滚/证据见M3-A-CLOSEOUT，剩余清单全部勾选。

通过范围仅为本机合成探索；未升级常驻库，未调用真实行情/外部模型，不验证投资有效性或生产运行，不进入M3-B/C。

## 第二轮独立复验（2026-12-14，历史）

**当前结论：仍不通过。** 首轮具体修复已有实测进展，但独立预测回测存在以下阻断；原定失败专项与正式页面闭环仍未交齐。下文首轮记录保留为历史。

| 严重度 | 位置 | 本轮证据与修复要求 |
| --- | --- | --- |
| P1 | `backend/prediction_backtests.py:30-57`、`backend/engines/predict_backtest_local.py:22-40` | 消费预测未重算内容摘要，只把登记摘要透传到结果。独立测试先完成真实训练，再修改 task_results.windows[0].artifacts.predictions[0].score；GET /predictions 正确返回409，但独立回测任务仍 succeeded。结果携带旧摘要，实际消费的是篡改预测。消费前核验完整内容、关联模型与数据/特征来源，损坏或缺失必须失败且不发布成功结果。 |
| P1 | `backend/engines/predict_backtest_local.py:25-37` | 独立回测只提取datetime/instrument/score，忽略预测的available_at及逐行lineage，绕过训练路径的m0.replay_scores校验。独立真实Qlib失败注入将所有预测available_at设为2099年，回测仍成功返回。必须校验可得时点并据真实冻结输入决定可成交会话，不得用pipeline生成的假定时点替代原记录。 |
| P1 | `frontend/src/identity/RegisteredModels.tsx`、`Trainings.tsx` | 已登记预测页面没有任何独立回测入口；训练页面也没有滚动窗口配置/分段编辑。API滚动与预测回测测试通过不能证明交接书第6项正式页面闭环完成。需补预测→策略/回测/报告关联及滚动配置的双语交互。 |
| P2 | `docs/M3-A-REMAINING.md` | 平台现金/持仓权益独立对账、train运行中取消/失效租约、引擎泄漏注入仍未闭环；不能只依赖通用任务测试及引擎内部断言。按原交接补专项证据，不新增阶段范围。 |

已执行：`backend/check.ps1 -SyntheticOnly` 的后端回归150 passed、1 skipped、2 deselected（131.89s），包含test_trainings全部9项；迁移head→base→head、43表隔离恢复与应用读取、Redis中断/outbox重放通过。前端npm run typecheck与npm run build通过。

新增独立专项：`.tmp/check-m3a-recheck.ps1` → 1 passed、1 failed（32.57s）：实际模型num_iterations=1与seed=123通过；预测篡改消费失败断言失败（实际succeeded）。`.tmp/test_m3a_availability.py`在与正式回测相同的提权进程权限下 → 1 failed（9.15s）：未来可得时间未被拒绝。初次沙箱内该测试因子进程失败而得到表面通过，已排除为无效产品证据；仅采用同权限复验结论。

完整正式浏览器加独立M3-A场景：8 passed、1 failed（1.9m）。新增`frontend/identity-tests/m3a-review.spec.ts`已实际完成创建数据集→页面提交202→真实Worker训练成功→查看结果→刷新后模型/预测登记保留；最后因预测区无任何回测入口失败，故未完成训练→预测→回测浏览器闭环。check.ps1因该失败退出1，finally执行了Worker/协调器与临时容器清理；不能把整条命令记为通过。

验证仅使用临时数据库/Redis、确定性合成数据和本机Qlib，不调用外部模型/行情，不操作常驻库。产品实现未修改；新增独立浏览器验收用例保留为回归门槛。

清理复核：提权只读查询确认8191/5191无监听、本轮API PID52924已退出，本轮Redis/PostgreSQL容器均不在docker ps中。

结论：不通过。当前为部分实现，不能结算M3-A完整完成。本次仅审查和独立测试，未修产品代码。

## 阻断与缺陷

| 严重度 | 位置 | 问题及复现证据 |
| --- | --- | --- |
| P1 | backend/engines/train_local.py:66,107 | 接收params并写入lineage，但fit_predict使用M0全局MODEL。独立实际引擎请求num_boost_round=1，模型文本实际为[num_iterations: 30]。登记参数与实际训练不一致；应将已验证参数传入引擎，并核对实际模型参数及seed。 |
| P1 | frontend/src/identity/Trainings.tsx:16 | api('trainings',body)未传第三参数幂等键；共享api仅在传key时设置Idempotency-Key，而POST /trainings要求该Header。独立接口模拟页面请求得到422，正式页面无法提交。应稳定生成并传入键，响应丢失重试复用、输入变化更新。 |
| P1 | docs/M3-A-REMAINING.md:5-10 | 原交接要求的滚动窗口、已登记预测→独立回测run、失败注入和完整训练浏览器场景仍未完成。训练内嵌回测不能替代预测驱动独立策略/回测任务；固定因子常量也未提供完整因子版本管理。补齐原清单，不属于新增范围。 |
| P2 | backend/app.py:333 / migrations/versions/024_m3a_training.py | researcher获trainings.submit却没有通用取消接口默认要求的audit.summary，也没有专用训练取消接口。独立测试：研究员可列出本人训练，取消本人queued任务返回403。页面也没有训练取消入口。应提供按所有者/工作区约束的训练取消，勿直接扩大系统管理权限。 |
| P2 | backend/trainings.py:27 | 类型检查前先比较segment元素。train=[null,29]抛出未捕获TypeError，而不是Pydantic ValidationError/422。先验证整数、长度及键，再检查顺序，补API失败用例。 |
| P2 | backend/check.ps1:32 | 阶段验收入口没有test_trainings.py。现有完整检查通过也不会覆盖M3-A训练新增路径；交付134项也不能取代已有M2的141项完整回归。应明确纳入新增测试并保留旧测试。 |

## 已执行

1. Claude的test_trainings.py三个测试独立运行通过，包含真实本机Qlib/LightGBM训练。
2. 审查者补充用例：最终合计4 passed、3 failed。失败为错误分段异常、真实模型参数不符、研究员取消403；缺幂等键返回422的复现断言通过。测试文件在platform/.tmp/test_m3a_acceptance.py，执行脚本platform/.tmp/check-m3a-acceptance.ps1，均为本机忽略目录，不作为产品测试交付。
3. 前端typecheck、生产build通过，但不证明交互能提交。
4. 浏览器审查未形成有效产品结论：首轮审查用例编码错误，已修正；停止等待进程后，后续运行因8191端口遗留服务冲突中止。不能把这两次算作产品失败或通过。

## 其他验收缺口

- models/predictions读取只返回登记记录，没有重新核验关联模型/预测内容摘要；交付声称的“sha256校验”目前主要是生成摘要，不等价于读取/消费时完整性验证。需补损坏/缺失专项及消费失败行为。
- lineage没有冻结引擎/依赖锁/适配器环境摘要，原始转换快照和回测曲线等只存临时目录随后删除；不能据登记ID声称原件可复现。
- UI写死[3,29]/[30,39]/[40,58]，与支持20—120会话的数据集配置不匹配；无滚动/分段编辑、自动完成刷新、取消及模型/预测到独立回测入口。
- 不足以证明全部尝试、测试使用记录、独立现金权益核对、取消/失效租约不会发布模型/预测，以及训练数据泄漏失败注入要求。

## 环境与限制

独立后端测试脚本的临时数据库/Redis已在finally清理。被中止的首轮浏览器审查可能留有本次测试API/Vite子进程（记录API PID44540、端口8191/5191），不能不核对PID归属就停止服务。最后一次读取进程归属并清理的提权请求被自动审批系统拒绝：额度耗尽，审批未能完成；不是动作被判定为不安全。该检查未执行，也未绕过，浏览器复验/进程清理保持未完成。

## 交回Claude的要求

先修上表P1/P2，再补齐M3-A-REMAINING全部原定项；新增回归应真实触发上述缺陷，不能改弱断言。按交接书连续完成开发后提供实际命令、结果和未完成项。不要宣布阶段完成，也不要自动进入M3-B/C。完成后再次由Codex独立验收。
