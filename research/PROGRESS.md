# QuantAI 研究进度

## 2026-12-14 · 第 1 轮完成

研究范围为 TSP 整体架构、基础依赖、授权边界和引擎可替换性。**结论为有条件继续研究，暂不选定底座。**

| 记录 | 本轮状态 |
|---|---|
| [00 产品目标](00-PRODUCT-VISION.md) · [01 方案 A](01-SOLUTION-A.md) · [02 方案 B](02-SOLUTION-B.md) | 建立 16 模块的统一验收场景和方案边界 |
| [03 TSP 架构](03-TSP-RESEARCH.md) · [04 仓库与许可](04-LICENSE-ANALYSIS.md) | 核对 7 个本地参考仓库、启动链、任务与外部制品，保留历史标签线索 |
| [05 引擎集成](05-ENGINE-INTEGRATION.md) · [06 数据架构](06-DATA-ARCHITECTURE.md) | 完成 TSP 替换范围初判，记录公共验收条件 |
| [07 可行性对比](07-FEASIBILITY-COMPARISON.md) · [08 决策记录](08-FINAL-DECISION.md) | 建立 17 维比较，成本、性能与最终决策待证 |

### 可复查的研究状态

- GitNexus MCP 可用。按工作区路径筛选，7 仓中 5 仓已登记并匹配 HEAD，2 仓未登记。TSP context 对应 v0.5.0，共 40,479 节点、97,659 边、711 条过程、0 嵌入。详细提交和许可只维护在 04。
- TSP query 报 FTS 扩展未安装，关键词检索退化。改用 Cypher 按文件定位、context、process 和 impact，再回查源码和直接导入。未安装扩展、修复或重建索引。历史标签只用 Git 只读查询。
- 未修改参考业务源码或现有平台，未安装业务依赖、启动服务、运行参考项目测试、调用付费 API 或大模型、下载金融数据。公开网页核验限于许可与发布元数据。

## 2026-12-14 · 第 2 轮完成

**路线建议更新为 A，详见 [08 决策记录](08-FINAL-DECISION.md)。** 已静态追踪 TSP 日线采集、增量与更正、复权、快照发布和回测读取，以同一问题复核 v0.3.37。证据见 [03 第 6 节](03-TSP-RESEARCH.md)，共享数据要求见 [06](06-DATA-ARCHITECTURE.md)，比较更新见 [07](07-FEASIBILITY-COMPARISON.md)。

TSP HEAD 与第一轮一致。GitNexus Cypher 和 context 定位调度分支及两个快照消费入口。impact 对 _apply_adj_factor 的三层上游查询命中 16 个符号，包含测试，仅作定位。未执行参考项目或测试，未改动 references。

### 后续研究入口

若继续选型，建议下一轮仅研究 Qlib 的数据 Provider 和时点隔离，验证 [06](06-DATA-ARCHITECTURE.md) 的清单能否无损映射到训练和预测。暂缓 TSP 全模块拆解。TradingAgents、fuyao、执行与组合等按轮另查。运行验证须单独提出范围、依赖、样本及通过条件并获得确认。
