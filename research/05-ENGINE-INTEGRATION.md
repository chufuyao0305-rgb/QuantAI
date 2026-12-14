# 引擎集成与可替换性

基于 [03 的运行路径](03-TSP-RESEARCH.md) 和 [04 的许可范围](04-LICENSE-ANALYSIS.md)。以下难度指保留 v0.5.0 宿主的相对改动面，尚无独立候选引擎通过功能或授权验收。

## 更换什么才能解除依赖

对 `backend/app` 的 Python 文件按 `^\s*(from|import) tivelo_<包名>\b` 检索。合计 80 个不同文件直接引用至少一个包，各行可重叠。包含函数内和类型相关导入，未覆盖动态加载，不能据此认定每个文件必改。

| 组件 / 命中文件 | 实际依赖与替换要求 | 判断 |
|---|---|---|
| Data / 26 | `data_providers/base.py`、`normalizer.py` 通过 sys.modules 转发至 legacy。另有 `enriched_generation.py` 的代次、`repository/daily_mixin.py` 的分区及 `indicators/pipeline.py` 的停牌过滤。应分别接管采集标准化、增量发布、缓存失效与快照读取 | 高。只写新 Provider 仍使用原契约 |
| Contracts / 33 | `backtest/entry_inputs.py` 用 Digest、canonical_bytes，`services/engine_jobs/daily_snapshot.py` 使用 SnapshotBundle、Contract。需独立定义标识、序列化、摘要、错误和版本迁移 | 高。改变摘要会影响旧产物引用，须保留读取或明确版本边界 |
| Market CN / 4 | `market_time.py` 转发交易时钟，`backtest/entry_inputs.py:168–169` 引入日历与预设。需按市场、证券和生效日建模，并确认外部执行器内部规则 | 直接入口少，正确性风险高 |
| Backtest / 40 | 日线可从 BacktestEngine 的矩阵输入与模拟结果切分。分钟回调、信号回测、因子 DSL、矩阵评分、优化、归档读写各有入口。见 `backtest/matrix.py`、`factors/dsl.py` 及 03 第 3 节 | 很高。外部成交器只覆盖一部分 |
| Extensions / 8 | `services/engine_jobs/price_variants.py` 在导入时依赖 EnginePackageStore。另有安装、激活与动态价格视图。若停用独立引擎包，需处理路由导入、持久任务和镜像依赖 | 中至高。可保留宿主页面插件，须核对共享入口 |
| Pro / 独立制品 | 仅承诺普通前后复权时可排除动态回放选项。若必须复现历史决策视图，需合法授权或独立实现逐时点复权并验证 | 可缩减功能，固定锚点不能直接证明历史可见性 |

## 建议的业务边界

1. 研究请求固定项目、证券池、截止时间、快照、研究假设和版本。AI 仅接收获准的可引用观测，缺数返回缺失原因。
2. 训练和预测产出带数据集版本、模型版本、预测时点、有效期的信号。策略将信号转为目标组合，执行器读取原价与交易约束，输出委托、拒因、成交、持仓、现金和指标证据。
3. 回测与模拟交易保留不同运行标识，共享假设和信号引用。复盘只读已完成产物，关联到同一研究记录。失败、部分完成和计划中的任务分别展示。

A 可由自建业务服务持有上述记录。B 可先由独立路由与扩展页映射任务，若要接管内置回测，则需改动第 1 表中的核心调用方，并核实安装清单和导入链已解除受限依赖。分进程有助于隔离环境，不改变权利范围。

TradingAgents、Qlib 与 fuyao 的接口、能力和双方案适配留待各自专题。尤其不能预设 Qlib 单独覆盖现有 DSL、快照、分钟回放和账本。
