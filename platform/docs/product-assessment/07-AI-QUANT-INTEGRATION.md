# 07 — AI + 量化融合能力专项评估

> **分析阶段**：阶段 5（只读源码深度审计）
> **核心审计对象**：`joint_screens.py`、`analyses.py`、`strategies.py`、`backtests.py`、`portfolios.py`、`reports.py`、`stock_research.py`、`engines/tradingagents_offline.mjs`、`worker.py`

---

## 一、核心定性结论

**结论：当前平台尚未实现真正的“AI 投研 + 量化研究”业务融合（融合维度成熟度 L2，真实 A 股融合度 L0—L1）。**

虽然系统同时拥有 AI 投研、量化研究、策略回测、联合选股等菜单，并投入大量工程实现了跨模块哈希溯源（Provenance），但从**信息流与决策融合的实质**来看，存在三大根本断层：

1. **AI 看不到任何真实的量化研究结果**：
   - 单股 AI 研究（`worker.py:213-218`、`deepseek_evidence.py:21-23`）仅向模型输入单只股票的日线 OHLCV 列表；**从未向 AI 传入量化因子得分、行业估值分位、Qlib 模型预测排名、策略回测绩效或组合风险暴露指标**。
   - 联合选股（`joint_screens.py:113-118`）中，子任务传给 TradingAgents 的 `evidence` 也仅含 4 天合成日线 `bars` + `prediction_id`/`prediction_sha256` 元数据，**模型甚至看不到候选股的量化模型预测分数（`raw_score`）与全市场排名（`quant_rank`）**！
2. **所谓的“AI 融合打分”实质上是确定性恒等式，不允许 AI 独立表达观点或与量化产生分歧**：
   - `joint_screens.py:228-234`（`validate_output`）将 `label` 硬性校验为 `close > open → up_session`、`close < open → down_session`、`close == open → flat_session`；若大模型返回任何与末日阴阳线不符的判断，直接抛 `JOINT_LABEL_INVALID` 拒收！
   - 随后 `joint_score = quant_weight * quant_score + (1 - quant_weight) * map_config[label]`（`joint_screens.py:280`）看似融合了量化与 AI，但 AI 贡献的数值部分完全等价于“最后一根合成 K 线是阳线还是阴线”，**不具备独立投研语义，也无法保留“AI 看空 vs 量化看多”的分歧证据**。
3. **跨模块融合链路被锁定在合成宇宙 `SYNTH_*` 上**：
   - 唯一实现了“量化预测 → 联合选股 → 不可执行策略草稿 → 组合目标权重 → 模拟交易下单”串联的模块，全部硬编码在 `SYNTH_0..3` 虚构标的上，与真实 A 股市场（智兔/腾讯/新浪/Baostock/PIT 回测）完全脱钩。

---

## 二、AI + 量化融合关键准则逐项核验

| 任务书融合核验准则 | 实际代码现状 | 合规性/达成度 | 源码证据 |
| --- | --- | --- | --- |
| **AI 能否获取真实量化因子评分？** | 不能。数据层与 AI 组装层无因子查询接口 | ❌ 未实现（L0） | `worker.py:213-218` |
| **AI 能否获取真实模型预测与排名？** | 仅 `joint_screens` 将 Qlib 合成预测作为外层筛选排序器，但传给 LLM 的 `evidence` 不含分数与排名 | ⚠️ 极弱（L1） | `joint_screens.py:113-121` |
| **AI 能否获取并解读真实回测结果？** | 不能。无“AI 分析回测报告/归因/优化建议”接口或 Prompt | ❌ 未实现（L0） | `backtests.py`、`pit_backtest.py`、`analyses.py` |
| **AI 能否读取投资组合风险与暴露指标？** | 不能。组合模块本身无风险/行业/风格暴露计算，AI 亦无组合分析入口 | ❌ 未实现（L0） | `portfolios.py` |
| **AI 不得自行编造量化结果 / 不得篡改确定性计算结果** | **正向亮点**：平台严格隔离了确定性计算与 LLM 文本输出——① `joint_screens` 用 `digest(evidence)` 与确定性公式算分；② `analyses` 固定 `recommendation=None` 并区分 `facts` 与 `inferences`；但单股在线模式未校验自由文本中提及的数字是否篡改输入 | ⚠️ 隔离机制好，文本核验缺失（L2—L3） | `joint_screens.py:216-236`、`analyses.py:55-57` |
| **AI 观点与量化信号不一致时，是否保留双方证据并解释分歧？** | 不能。单股无量化观点可对比；联合选股强制 LLM 输出等于末日涨跌标签，不支持独立多空分歧建模与解释 | ❌ 未实现（L0） | `joint_screens.py:229-234` |
| **AI 辅助量化策略生成与安全校验** | 不能。无自然语言→策略 JSON/DSL 生成，无静态安全审查与人工确认发布流程 | ❌ 未实现（L0） | `strategies.py` |
| **正向引用链路：AI 报告 → 策略 → 回测** | 实现了 `strategies.source_report_id` 绑定单股离线/fixture 报告的 `provenance`（`report_id`/`dataset_sha256`/`as_of`），回测可沿用同一快照（`backtests.source_rows`） | ⚠️ 仅“引用同一份合成行情快照”，AI 报告内容并未改变策略逻辑（L2） | `strategies.py:95-105`、`backtests.py:143-159` |

---

## 三、阶段 5 发现的融合专项问题

1. **【P1 缺陷 IQ-01】联合选股预检预算校验漏乘候选数量**：
   - `joint_screens.py:138` 仅执行 `live_budget.check_available(db, inputs['model']['max_output_tokens'])`（只校验 1 次调用成本），而实际最多并发派发 `candidate_limit`（最多 5 个）子任务，每个子任务各自向 `live_model_calls` 预留 ~2.10 元（5 个即 ~10.50 元），导致预检通过但执行中途因余额不足部分子任务失败！
2. **【P1 缺陷 IQ-02】联合选股融合逻辑退化为 K 线阴阳线映射**：
   - `joint_screens.py:229-233` 要求 LLM 复述 `close > open` 的机械标签，失去 AI 结合财报、公告、新闻、风险与量化的增量价值。
3. **【P1 缺陷 IQ-03】报告→策略→回测链路仅限 `fixture` 快照，屏蔽真实 A 股**：
   - `backtests.py:148` 硬编码 `AND s.source_id='fixture'`，即使用户用 DeepSeek 对真实 A 股（如 `000001.SZ`）生成了研究报告并绑定为策略来源，点击回测时也会因 `source_id='zhitu'` 直接报 `BACKTEST_EVIDENCE_MISSING`！
