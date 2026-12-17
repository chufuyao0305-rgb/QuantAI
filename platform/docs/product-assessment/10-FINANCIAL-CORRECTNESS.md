# 10 — 金融数据及量化计算正确性专项分析

> **文档状态**：**部分完成**
> - **第一部分（金融数据、PIT、复权、时点、退市与授权）**：已完成（阶段 2 源码审计）。
> - **第二部分（量化训练/防泄漏、策略撮合、A 股交易规则、回测指标与可复现性）**：待阶段 4 审计后补完。

---

## 第一部分：金融数据与 Point-in-Time 正确性（阶段 2 已完成）

### 1. Point-in-Time（PIT）历史时点与可得时间口径

| 检查项 | 真实源码实现 | 正确性判断 | 源码证据 |
| --- | --- | --- | --- |
| **日线行情 `available_at`** | 快照管道（`snapshots.py:131`）显式设为 `available_at=None, backtest_allowed=False`（诚实）；PIT 管道（`pit_data.py:144`）设为 `{date}T15:00:00+08:00` | 日线收盘价在 15:00 可得、次日开盘交易在概念上合理；但**不适用于未收盘当日拉取的数据**（`pit_data.prepare` 未校验 `end_date < Shanghai_today`，若盘中运行会写入当日未收盘 K 线并错误标为 `15:00:00+08:00`！） | `pit_data.py:144, 248`、`app.py:1066`（对比 `online_sync` 在 `app.py:1032` 校验了 `end_date >= today`） |
| **三大财报 `jzrq` vs `plrq`** | `zhitu_fundamentals.py:79-88` 强制解析报告期 `jzrq` 与披露日期 `plrq`，校验 `disclosed >= report`，保留 `(report_period, disclosed_at)` 多版本（含更正/重述） | **设计正确**，能有效防止用报告期代替公告期引入 1—4 个月财报前视偏差 | `zhitu_fundamentals.py:79-88` |
| **财务指标 `cwzb` 披露时间** | `zhitu_fundamentals.py:105` 将 `cwzb` 写入 `disclosed_at=None`；`pit_data.py:37` 声称 `indicator_disclosure_inferred_from_statements`，但 `pit_data.py:165-168` **实际从未推断** | **名实不符**：`cwzb` 缺乏时点边界，目前不可用于无前视的基本面因子计算 | `zhitu_fundamentals.py:105-106`、`pit_data.py:37, 165-168` |
| **Baostock 估值 `pe_ttm`/`pb_mrq` 时点** | `pit_data.py:188` 将 Baostock 日频估值标为 `{date}T15:00:00+08:00`，并附带 `valuation_ttm_disclosure_basis_unverified` 限制标签 | **存在隐性前视风险（平台已诚实标注但未解决）**：Baostock 历史 `peTTM`/`pbMRQ` 内部是否按严格财报披露日回算、是否包含事后重述并无上游保证 | `pit_data.py:41, 184-188`、`engines/baostock_local.py:73-81` |

### 2. 幸存者偏差、历史股票池与退市/ST/停牌状态

| 检查项 | 真实源码实现 | 失真风险分析 | 源码证据 |
| --- | --- | --- | --- |
| **历史股票池与幸存者偏差** | `pit_data.submit` 需用户手动输入最多 200 个 `codes`；无历史指数成分股变更表（如沪深 300/中证 500 历史调入调出），无全市场历史在市清单 | **高幸存者偏差风险**：用户凭当前记忆或当前成分股输入股票列表时，天然漏掉历史退市股；`pit_universe` 表甚至未建 `delisting_date` 列（仅存于 `manifest.json`） | `pit_data.py:28, 300-302`、`040_pit_data.py` |
| **退市股票支持** | `astock_market.tencent_daily()` 与 `baostock_local.py` 实测可获取退市股历史行情与 `out_date`；但 `pit_data.prepare()` 同时强制调用智兔 `statements`/`indicators`/`listing_date` | 若智兔接口对部分退市股无数据或返回空列表，整个 `pit_prepare` 直接抛 `ONLINE_RESPONSE_REJECTED` 失败，实际难以批量纳入退市股消除幸存者偏差 | `pit_data.py:260-268`、`zhitu_fundamentals.py:72, 94` |
| **ST 与停牌状态** | `baostock_local.py:75-81` 采集了 `tradestatus` (`trading`) 与 `isST` (`is_st`) 进入 `valuations.parquet`；但腾讯日线采集 `astock_market.py:114` 遇到 `volume <= 0` 直接抛异常拒绝；智兔在线同步 `zhitu_online.py:61` 遇到 `sf != 0` 或 `v <= 0` 也直接拒绝 | ① 停牌状态仅在估值表存在，未融入统一日线表；② 含停牌日的标的在抓取日线时可能整窗被拒 | `engines/baostock_local.py:75-81`、`astock_market.py:114`、`zhitu_online.py:61-65` |
| **涨跌停状态** | 全代码库数据层**无涨跌停价、涨跌停标记（一字板/封板）及分板块涨跌幅规则（主板 10%、ST 5%、创业板/科创板 20%、新股前 5 日无限制）字段** | 下游任何回测与模拟交易均无法校验一字涨停买不进、一字跌停卖不出的真实 A 股流动性约束 | `pit_data.py`、`snapshots.py`、`astock_market.py` |

### 3. 复权方式、分红除权与公司行为

- **核心风险（严重失真）**：
  1. **PIT 价格数据仅存不复权 `raw`，新浪复权因子只存不用**：`pit_data.py:140` 固定传 `adjust=""` 抓取腾讯不复权原始价，虽另外从新浪抓取了 `qfq`/`hfq` 复权因子塞进 `manifest["adjust_factors"]`，但**既未计算复权价，也未在 `bars.parquet` 落盘，且 `pit_backtest.py` 完全未读取该因子**。
  2. **跨除权除息日收益率与动量信号严重失真**：在不复权序列上计算 `close[t] / close[t-window] - 1`（如 `close_momentum`）或个股 20 日涨跌幅（`extra.tsx:499`），一旦遇到高送转或大额分红除权日（如 10 送 10），不复权收盘价腰斩，会被误判为 `-50%` 暴跌信号，同时回测账本未计入分红现金与送转股数，导致**策略信号与回测净值双重失真**！（平台虽在 `RESTRICTIONS` 中标注了 `raw_price_corporate_action_gap_unmodeled`，但对跨除权回测结果而言仍属实质计算失真。）
  3. **多源复权因子一致性未验证**：腾讯原始价与新浪复权因子来自两家不同免费站，未做除权日对齐与复权价交叉核验。
  4. **快照管道无前复权（`qfq`）**：`bars.py` 仅支持 `raw` 与 `br`（后复权），且 `app.py:666` 硬性拒绝 `adjustment_version_id is not None`。

### 4. 成交量单位与交易日历

- **成交量单位推断风险**：
  - `zhitu_online.py:72` 通过 `low <= amount / (volume * scale) <= high` 在 `(1, 100)` 间反推单位，科学严谨；但 `astock_market.py:118` 仅按 `digits[:3] in ("688", "689")` 猜测科创板为股、其余为手且用 `int(volume)` 截断小数，**缺少用成交额/价格区间反证单位的保护**，也未覆盖北交所规则。
  - `zhitu_realtime.py:40-48` 在 `1_000_000`（万手）与 `100`（手）之间加 ±2% 容差反推，遇低成交或涨停板边界可能返回 `unknown`。
- **交易日历失真风险**：
  - 真实 A 股全部使用 `observed` 日历（从单股有行情的日期反推），而非上交所/深交所正式交易日历。若某只股票长期停牌，其观测日历直接缺失这些交易日，导致跨标的组合对齐、持仓天数（`hold_days`）与年化指标出现偏差。

### 5. 股票代码体系与市场边界

- `snapshots.py:21` `ZHITU_CODE_PATTERN = r"^(?:(?:60|68)[0-9]{4}[.]SH|(?:00|30)[0-9]{4}[.]SZ)$"`：
  - 不支持北交所（`.BJ`，`43`/`83`/`87`/`920`），不支持 ETF/指数/可转债，不支持港股/美股。
  - `astock_market.py:31` 遇到裸码 `920xxx` 会按 `digits[0] in "69"` 误判为上交所 `sh920xxx`。
- `local_symbol`（6 位裸码）vs `provider_symbol`（带 `.SH/.SZ`）vs `CN:SZ:000001` 规范键未封装统一的值对象，已直接引发 `stock_research.py` 与 `extra.tsx` 的双端 Bug（见 `03-DATA-CENTER-ASSESSMENT.md` 缺陷 DC-02）。

### 6. 数据来源追溯与授权/再分发限制

- **正面表现**：
  - 所有快照与 PIT 数据集均持久化了 `manifest.json` SHA-256、源响应 SHA-256、抓取时间与显式 `restrictions`（`personal_only`、`scraped_public_unlicensed`、`no_backtest`、`valuation_ttm_disclosure_basis_unverified`），未将爬取数据伪装为商业授权数据。
- **合规与边界风险**：
  - 腾讯、新浪、Baostock、巨潮/东财/财联社/华尔街见闻均属于**无商业再分发授权的公开接口/抓取源**，严格仅限本机个人研究评估，**不可直接用于团队共享部署、对外 SaaS 或商业化产品**。
  - 智兔免费档同样无商业再分发授权，且 `POST /api/v1/pit-datasets` 当前未校验工作区授权隔离（DC-03）。

---

## 第二部分：量化训练、策略撮合与回测正确性（阶段 4 已完成）

### 7. 训练、验证、测试集时间隔离与防过拟合

| 检查项 | 真实源码实现 | 正确性判断 | 源码证据 |
| --- | --- | --- | --- |
| **时间隔离与跨界标签清除（Purge）** | `trainings.py:42-43` 强制 `train[1] < valid[0]`、`valid[1] < test[0]`；`engines/train_local.py:29-38`（`validate_selected`）强制检验特征日与次日标签日均严格落在本分段内，清除所有跨分段边界样本 | **正确性极高**，是当前平台最严谨的量化工程设计之一 | `trainings.py:42-43`、`engines/train_local.py:29-38`、`engines/training_guard_checks.py` |
| **预处理拟合隔离（Data Leakage）** | `StandardScaler().fit(features.loc[selected['train']])` 仅拟合训练段，再 `transform` 验证段与测试段；且 `inference` 数据集只含特征不含标签 | **无预处理泄漏** | `engines/train_local.py:50-68` |
| **模型过拟合防控** | 具备 `early_stopping_rounds` 验证集早停与 `rolling` 滚动窗口验证；但缺少测试集 IC/Rank IC/分层收益/样本外衰减监控与显著性检验 | 机制框架正确，但因完全运行在随机合成数据且缺乏模型评估指标，尚未在真实市场检验过拟合风险 | `trainings.py:12, 81-95` |

### 8. 撮合假设、A 股交易规则与回测失真源汇总

| 金融约束 | 真实源码实现（PIT & 基线引擎） | 失真严重度 | 源码证据 |
| --- | --- | --- | --- |
| **A 股最小交易单位（100 股/手）** | `backtests.py:95`、`pit_backtest.py:213` 均以 `trade_unit = 1`（1 股）取整下单；仅 Qlib 合成配置与 `paper.py` 使用 100 股 | **高（失真）**：高价股（如茅台 1500 元×100股=15 万）在 10 万本金下现实中根本买不起 1 手，但 PIT 引擎按 1 股允许买 63 股，彻底失真 | `backtests.py:95, 132`、`pit_backtest.py:213, 261` |
| **A 股涨跌停约束（一字板/封板）** | 全回测引擎（基线/Qlib/PIT）均**无涨跌停价格与成交限制** | **高（失真）**：动量策略在一字涨停开盘时能 100% 买入、跌停时能 100% 卖出，系统性高估动量/反转策略收益 | `backtests.py:70-107`、`pit_backtest.py:182-227` |
| **停牌与退市处理** | ① `backtests._run_backtest:108` 遇任一标的某日无行情直接 `StopIteration` 崩溃；② `pit_backtest.run_valuation:223` 将停牌/退市持仓当日市值计为 **`0`**；③ `valuation_as_of` 只检查 `signal_day` 停牌，不检查次日 `trade_day` 是否临时停牌 | **极高（P0 崩溃 + 净值假暴跌）** | `backtests.py:108-109`、`pit_backtest.py:194-224` |
| **A 股 T+1 规则** | 规则/估值策略均为“前收盘信号 → 次日开盘交易 → 至少持仓 1 日”，默认不触发当日回转；但无显式 T+1 持仓冻结校验（`paper.py` 模拟交易有显式 `sell_delay=1` 批次账本） | **中（依赖策略巧合，非引擎硬约束）** | `pit_backtest.py:193-222`、`paper.py:57` |
| **交易成本（佣金/最低佣金/印花税/滑点）** | 固定写死 `open_cost=0.0005`、`close_cost=0.0015`、`min_cost=0`、`tax_model=None`、`slippage_model=None`；且 `run_valuation` 调仓日强制全平再重买导致虚假双边费用 | **中—高（失真）**：小资金高频交易缺少 5 元最低佣金与冲击滑点将严重虚增净值，而全平重买又人为夸大换手损耗 | `backtests.py:131-132`、`pit_backtest.py:201-221, 260-261` |
| **复权与分红除权（跨公司行为）** | PIT 引擎直接在 `raw` 不复权价上算动量信号并成交，完全不处理分红现金、送股、转增股与配股 | **极高（P0 失真）**：任何跨越分红/送转除权日的多年回测，净值与动量信号必然严重错误 | `pit_backtest.py:66-74, 268` |
| **财报重述取值方向** | `pit_backtest.py:115, 121` 对同一报告期存在多个披露日时保留了最早披露而非最新有效重述 | **中（计算偏差）** | `pit_backtest.py:110-126` |
| **基准指数与风险调整指标** | 仅支持 `synthetic_zero_return_series`，无真实基准指数（沪深300/中证500等）；PIT 回测不输出年化/最大回撤/夏普/波动率/换手率；全平台缺失索提诺、卡玛、胜率、盈亏比 | **高（评估失真）**：无法判断策略是否跑赢大盘及真实风险收益比 | `backtest_metrics.py:50-51`、`pit_backtest.py:263-265` |

### 9. 版本化与回测可重复性评估

- **优势**：合成/Qlib 轨道（`versioned_runs.py`、`strategy_versions.py`、`backtest_comparisons.py`）实现了金融工程级的版本冻结——冻结策略配置 SHA-256、数据快照哈希、环境包版本与适配器代码哈希，读取与对比时二次校验防篡改，支持一键 `reproduce` 复现。
- **短板**：
  1. 真实 A 股 PIT 回测被排除在 `versioned_runs` 与 `backtest_comparisons` 之外；
  2. `versioned_runs.py:23-28` 硬编码 Windows 路径（`.venv-m0-qlib/Lib/site-packages`、`Scripts/python.exe`），在 Linux 下无法计算环境指纹导致复现接口不可用。
