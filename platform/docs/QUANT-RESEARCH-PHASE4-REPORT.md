# 量化研究中心第四阶段实施报告

日期：2026-12-30（Asia/Shanghai）。范围仅第四阶段。第五、六阶段未实施。正式环境未部署，常驻数据库与原始归档未改。

## 1. 任务状态

| 编号 | 状态 | 结论 |
|---|---|---|
| 4.1 核验真实数据来源 | 已完成 | 在线采集、缓存、历史归档分通道核验；客户端不能自行声明已核验 |
| 4.2 交易日历、缺失分类与质量报告 | 已完成 | 使用 baostock 交易日历；就绪 / 受限 / 阻断；停牌须有证据 |
| 4.3 统一 A 股成交与费用规则 | 已完成 | 公共规则表记录制度来源与生效日；独立账本按规则复算 |
| 4.4 保证报告可重现 | 已完成 | 冻结日历、规则、费用；版本不兼容拒绝重放且原报告不变 |
| 4.5 真实数据回归和交付 | 已完成 | 真实归档、330 日真实湖、泄漏检查、浏览器验收均有运行证据 |

第四阶段完成条件已满足：P0 验收项均有实际通过证据，且 `test_lake_research.py` 滚动回测与 `test_real_filings_do_not_leak_before_disclosure` 均运行通过，无跳过。

## 2. 改动、接口、迁移与兼容

新增：

- `backend/source_verify.py`、`backend/exchange_calendar.py`、`backend/dataset_quality.py`、`backend/research_ledger.py`
- `backend/fixtures/cn_exchange_calendar.json`、`real_halt_evidence.json`、`real_ipo_evidence.json`
- `backend/migrations/versions/073_quant_phase4.py`
- `backend/test_quant_phase4.py`
- `frontend/identity-tests/quant-phase4.spec.ts`

主要修改：`cn_market_rules.py`、`datasets.py`、`pit_data.py`、`real_bars.py`、`trainings.py`、`factor_eval.py`、`prediction_backtests.py`、`versioned_runs.py`、`backtest_comparisons.py`、`lake_dataset_export.py`、`backtest_engine_unified.py`、`engines/predict_backtest_local.py`、`routers/quant_routes.py`、正式页 `datasets.tsx` / `models.tsx`、`messages.ts`、`check.ps1`。

接口变化：

- `GET /api/v1/datasets` 增加 `isolated` 列表；详情可读取被隔离记录。
- `GET /api/v1/datasets/{id}` 返回核验、质量、日历与缺口。
- 训练、因子、预测回测要求来源已核验且质量为就绪。
- 预测回测报告增加 `verification`、`quality`、`calendar_version`、`rule_version`、`fee_breakdown`、`rejects`、`benchmark`。
- 版本比较增加 `calendar_version`、`rule_version`。
- 重放在日历或规则版本不兼容时返回 `CALENDAR_VERSION_INCOMPATIBLE` / `RULE_VERSION_INCOMPATIBLE`。

迁移：head 为 `073_quant_phase4`，基于既有未提交的 `072_research_signals`。`quant_pit_*` 视图只保留已核验且质量为就绪或受限的数据集。回滚：`alembic downgrade 072_research_signals`。临时库已执行 `073 → 072 → 073`。

历史兼容：无法核验或质量阻断的旧记录保留原始内容，从研究入口隔离，不覆盖历史标签。读取历史报告不因当前日历或规则版本变化而改写。

未改与第四阶段无关的 AI 研究、选股等未提交文件。

## 3. 真实数据来源与覆盖

| 数据 | 来源 | 覆盖 | 摘要 |
|---|---|---|---|
| 小样本日线归档 | 腾讯公开日线 + 新浪复权因子，`real_daily_bars.json` | 5 只股票，2024-07-01 至 2024-12-31，125 个交易日 | 文件 SHA-256 `55981433ae81ae4528c138d6987d6d36f8c194abe45a66ab0f309d679c530712` |
| 交易日历 | baostock `query_trade_dates` | 2020-01-01 至 2026-12-31，SH/SZ/BJ | 文件 SHA-256 `042a2dbf7dc437c05935bdbdf2d29b1038d740f8d76e253292f9eaf2425496a8`；内容摘要 `9a6438a16a824b69b264e9d97c51da7530a5f4ab14adb27b1ae8329e77398509` |
| 停牌证据 | baostock `query_history_k_data_plus` | `CN:SH:600070` 在 2024-09-04/05/06 `tradestatus=0`；对照 `000001.SZ` 正常交易 | 文件 SHA-256 `2440d0d8e7e95d01cac17ac0f2a3e781d59c9cc23ca75798aa186de146af80ae` |
| 新股窗口 | baostock | `CN:SH:603375` 盛景微，上市日 2024-01-24 | 文件 SHA-256 `cf14d0c0080902c39afc8bf98348ce18f478b43daf2968a4db5264788f06d99c` |
| 真实湖 | 已授权 TDX 日线包 + baostock 财报 | `platform/.tmp/phase4-real-lake`，330 个交易日，2025-08-20 至 2026-12-29；末日 5582 只证券；5 只样本股 2023Q1–2025Q4 共 60 条披露，含 2024 年下半年 ROE | 仅临时目录，未写入常驻湖 |

小样本只用于基础回归，不代表全市场或多周期表现。正式、开发、测试验收均使用上述真实归档或真实湖，未使用合成行情、虚构财报或伪造研究结果。

制度出处写入 `cn_market_rules.RULE_TABLE`：印花税减半（财政部 税务总局公告 2023 年第 39 号，2023-08-28）、创业板 20%（2020-08-24）、主板注册制新股前 5 日无涨跌幅（2023-04-10）、过户费统一 0.01‰（2022-04-29）。佣金、最低收费和滑点单独标记为模拟假设。

## 4. 测试命令与结果

隔离环境：临时 PostgreSQL `qa_test`、临时 Redis、临时制品目录。数据库连接只指向临时实例。

后端验收（含真实湖）：

```text
pytest -q -rs --tb=short
  test_quant_phase4.py test_factor_eval.py test_trainings.py test_quant_workspace.py test_quant_phase3.py
  test_pit_quant_loop.py test_joint_lake_research.py test_lake_research.py
  test_stage_g_quant_and_fundamentals.py::test_factor_decay_monitor_detects_statuses
  test_stage_h_combo_and_pit_factors.py::test_pit_fundamental_factors_without_disclosed_data
  test_stage_h_combo_and_pit_factors.py::test_real_filings_do_not_leak_before_disclosure
  test_m3b.py::test_real_prediction_versions_comparable_reports_and_evidence_failure
  test_pit_backtest.py test_pit_data.py
```

结果：`75 passed, 1 warning in 575.68s`，退出码 0。失败 0，跳过 0。`test_quant_phase4.py` 收集 16 项并全部通过。

前端：

- `npm.cmd run typecheck` 退出码 0
- `npm.cmd run build` 退出码 0

浏览器（隔离 HTTPS 5191，真实 PIT）：

```text
playwright test --config=playwright.identity.ts --grep "M3-A independent|Phase 4 dataset quality"
```

结果：`2 passed (1.6m)`。Phase 4 用例覆盖质量报告、训练、预测回测明细（规则版本、交易日历版本、实际使用基准、费用构成、来源已核验），以及损坏来源后的隔离与阻断提示。

迁移：临时库 `alembic current` 为 `073_quant_phase4`；`downgrade 072_research_signals` 后再 `upgrade 073_quant_phase4` 成功。

验证类别：

- 离线归档验证：夹具摘要、日历、停牌、新股、除权、费用生效日
- 实际引擎运行：训练、预测回测、版本重放、数据湖滚动回测
- 浏览器验证：正式量化页
- 正式环境验证：未做，也未宣称上线

## 5. 遗留问题

1. Qlib 预测回测内部仍使用统一 `limit_threshold=0.095` 和开平仓费率 `0.0005/0.0015`。独立账本使用共享佣金、印花税、过户费。报告以 `engine_note` 披露该差异。数据湖导出已按板块规则写入涨跌停标记，湖引擎费率仍是引擎假设。
2. 日线无法验证排队位置和盘中成交顺序，开盘成交不使用当日收盘后才知道的成交量。
3. 退市整理、科创板 200 股单位等规则已写入公共表，但本次真实事件验收覆盖的是停牌、主板涨跌停、创业板/主板规则日、603375 新股窗口、601318 除权和印花税生效日。未单独跑到的制度场景保持为规则实现，不以虚构事件充当验收。
4. 5 只股票小样本不能外推全市场收益。330 日真实湖只证明该窗口可运行滚动回测，不是正式环境上线证明。
5. 第五、六阶段未开始。
6. 工作区仍保留与本阶段无关的未提交改动，本次未覆盖。

## 6. 回滚

1. 应用回退到不含第四阶段代码的版本。
2. 仅在目标临时库或经授权的库执行 `alembic downgrade 072_research_signals`。
3. 不要对常驻库执行本次未授权迁移。
