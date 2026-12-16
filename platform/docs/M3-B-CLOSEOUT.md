# M3-B 策略版本与多回测比较交付

日期：2026-12-14（Asia/Shanghai）。状态：**本机合成探索范围实现并验收通过**。B-01—07与M3B-01—13已闭环，范围按[正式交接书](CLAUDE-M3-B-HANDOFF.md)，不进入M3-C/M4。

## 实现与兼容

- 027增加strategy_versions、strategy_version_keys、versioned_runs、backtest_comparisons。原strategies.id作为系列ID，旧数据补v1，旧POST摘要语义与旧ID保持不变；版本独立ID、序号、父版本、冻结名称/配置/来源/摘要。管理员管理，研究员读/运行/比较，私有run和比较按owner及workspace隔离。
- 规则窗口1—30；冻结预测排名topk/n_drop验证证券数并实际传入Qlib。既有backtests/prediction_backtests增量接受strategy_version_id，保留旧调用；矛盾引用422。新能力冻结输入，不重新训练或切latest。
- run保存输入、来源摘要、策略版本、实际日期/股票池/资金/币种/基准/执行口径及环境清单。环境含适配器/依赖锁、量化环境主要包版本和解释器摘要。复现新建run及reproduced_from；不兼容环境拒绝复现，完整历史报告仍可读。
- 统一指标来自未舍入权益和实际成交，metric schema v1；缺失返回null/reason，初始资金点保留，年化仅为252合成会话假设。
- 比较固定2—8个有序成功run，保存来源摘要、口径和报告。策略/信号差异为实验变量，其余口径差异标不可比，不换汇/取交集/排名。GET/导出重验来源；列表显示来源校验失败。旧manifest缺项不可比，保留原值，不猜测历史配置。
- 正式页面提供系列/版本派生、具体版本运行、复现/取消、比较表、权益/回撤图、来源、JSON导出、双语与失败重试。图表有形状/虚实线及无障碍名称。

## 改动入口

新增后端`strategy_versions.py`、`versioned_runs.py`、`backtest_metrics.py`、`backtest_comparisons.py`、`test_m3b.py`与027迁移；新增`frontend/src/identity/StrategyResearch.tsx`及`identity-tests/m3b.spec.ts`。接线app/worker/strategies、预测证据读取和既有Qlib桥接；原型Mock未改。check.ps1纳入新专项，check_restore增加恢复后版本/报告/导出应用读取。

## 必需证据映射

| 标准 | 稳定证据入口 |
| --- | --- |
| M3B-01 | test_versions_immutable_idempotent_and_legacy_compatible、test_pre_m3b_strategy_fingerprint_is_reused |
| M3B-02 | test_rule_qlib_version_parameters_and_fixed_reproduction、test_real_prediction_versions_comparable_reports_and_evidence_failure：真实Qlib参数/持仓上限/订单变化 |
| M3B-03 | 保留M3-A完整性/未来可得时间专项；新增预测来源、物理文件缺失和恢复读取 |
| M3B-04 | 规则/预测实际复现，新增版本后原输入/订单/权益不变；环境不兼容拒绝，旧记录有reason |
| M3B-05 | test_metrics_independent_formulas_and_null_reasons；M3-A逐日现金/持仓/权益独立对账保留 |
| M3B-06 | 同一冻结预测2版本＋1复现共3run可比，指标/初始点保留 |
| M3B-07 | test_comparability_all_material_differences逐字段参数化；实际Qlib不同规则窗口及浏览器规则/预测来源差异 |
| M3B-08/09 | 输入/顺序/幂等/权限/篡改专项，包含同空间其他用户私有run拒绝 |
| M3B-10 | 五种取消/租约/超时/迟到故障及实际子进程清理，真实Celery/Broker重放与重复投递 |
| M3B-11 | 报告/源结果篡改、实际文件缺失拒绝，恢复原件后读取成功；旧回测来源也校验；页面与导出一致 |
| M3B-12 | m3b.spec.ts实际训练来源→系列v1/v2→分别运行→复现→比较/图表/来源/导出/刷新/双语→不可比/失败重试；保留9条既有正式浏览器 |
| M3B-13 | 空库升降级、旧ID/摘要兼容、有历史数据拒绝降级；恢复后版本/比较/导出与摘要对账 |

## 迁移与回滚

常驻库未升级。启用前停写，按既有backup流程备份数据库与artifact并verify，再在backend执行alembic upgrade head至027。027扩展策略kind并给旧策略补v1，不修改旧任务结果。

空库可head→base→head；存在策略版本、版本回测或比较历史时，027降级拒绝并保留原库。回退应恢复升级前一致性备份，不删除历史绕过保护。恢复演练仅为本机小规模合成样本，不是生产RPO/RTO或离机备份验收。

## 开发验证与限制

开发专项24项通过；旧策略指纹兼容及物理文件缺失/恢复补充2项通过。首次浏览器发现ECharts覆盖无障碍名称，已固定双语description；英文Close定位歧义修正测试选择器后M3-B完整场景通过（1.5m）。最终全量结果在验收结束后记录，不以开发专项替代阶段结论。

最终验证：

- `backend/check.ps1 -SyntheticOnly -ApiOnly`退出0：184 passed、1 skipped、2 deselected（370.15s），包含26项M3-B专项与所有原测试；迁移027的head→base→head通过。
- 同入口恢复47表/3011行/2个文件；数据库内容及文件摘要一致，恢复后的策略版本、比较报告及鉴权导出实际读取通过；Redis中断/outbox重放通过。仅本机合成小样本恢复，不是生产RPO/RTO。
- `backend/check.ps1 -SyntheticOnly -BrowserOnly`退出0：完整正式浏览器10 passed（4.0m），保留全部9条原测试；M3-B实际训练、版本回测/复现、图表/来源/报告导出、刷新、双语、不可比及失败重试通过。
- frontend `npm run typecheck`与`npm run build`退出0，最终build22.38s；阶段未启用容量测量。

首次完整浏览器并发批次为9 passed/1 failed：自选重新打开日线弹窗未出现预期3行，非M3-B场景失败。隔离验收仅有一个Celery solo消费者，现将浏览器文件设为workers=1，保留原断言和30s等待，并开启失败trace/截图；相同旧流程17.4s通过、最终10条全部通过。记录该失败，不据首次超时臆断产品根因，也不以扩大超时或删除断言收口。新增旧策略夹具的JSON字面量曾被SQLAlchemy识别为绑定参数，改用参数化JSON后通过。

本地证据：`.tmp/m3b-final-verification.json`保存命令/结果/代码与报告截图摘要；`.tmp/m1-check-b6804c90a2d04602a873c581af91e8db-backup/`及旁边`-recovery.json`为本轮恢复证据；`frontend/test-results/m3b-comparison.png`为真实比较页面截图。备份/环境不提交Git。

清理复核：真实Worker/协调器heartbeat stopped检查通过；8191/5191无监听，本轮API进程已退出；两套临时Redis/PostgreSQL容器均不在docker ps中。文档相对链接检查通过。

仍限本机合成探索；strict、完整市场规则、真实数据/模型有效性、AI联合评分和生产部署未验收。未新增外部调用、购买或真实资金接口。
