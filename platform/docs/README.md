# QuantAI 规划与设计文档

依据：[建设任务书](../../docs/QuantAI-建设任务书.md)。本目录记录设计，不代表产品已实现。

## 当前交付

个人自选分组、独立备注和固定版本的日线详情已通过本机验收。使用前升级到 006_watchlists，详见 [运行说明](../backend/README.md) 和 D-023。

正式工作区已支持按快照查看历史日线、成交量和股票详情，详见 D-022。数据为本机已导入样本，使用方式见 [运行说明](../backend/README.md)。

已完成快照关联证券身份、供应商代码及日历版本的本机验证。智兔仅显示观测日期，测试时段使用合成日历。详见 D-021。

M1 本地日线样本已接入任务队列与快照存储。默认使用明确标记的合成样本，智兔固定样本需绑定个人工作区。详见 [D-020](13-DECISIONS.md) 与 [本地配置](../backend/README.md)。

已按 D-017 进入 M1。身份与工作区、任务幂等与崩溃恢复、取消与 SSE 重放已通过本机验收，详见 [本地运行说明](../backend/README.md)。P0 前端原型独立保留。M0 已验证真实日线样本读取、Qlib 训练预测回测及 Python 3.11/3.12 对照、TradingAgents 离线事件及取消。CN 个人评估仍有取消终态缺口。最新范围与限制以 PROGRESS 为准。

- [当前进度与待确认问题](PROGRESS.md)
- [研究计划](RESEARCH-PLAN.md)
- [开源研究与版本基线](01-OPEN-SOURCE-RESEARCH.md)
- [待确认决策](13-DECISIONS.md)
- [项目执行规范](../AGENTS.md)

## 任务书交付物索引

全部文档已创建；研究事实、设计方案、实施待验证项在各文件中分别标明：

- [00 项目定位与范围](00-PROJECT-OVERVIEW.md)
- [01 开源核心机制与复用方案](01-OPEN-SOURCE-RESEARCH.md)
- [02 产品需求与优先级](02-PRODUCT-REQUIREMENTS.md)
- [03 功能架构与模块职责](03-FUNCTIONAL-ARCHITECTURE.md)
- [04 菜单与页面设计](04-MENU-AND-PAGE-DESIGN.md)
- [05 业务流程与状态](05-BUSINESS-WORKFLOWS.md)
- [06 技术架构](06-TECHNICAL-ARCHITECTURE.md)
- [07 数据库与数据版本](07-DATABASE-DESIGN.md)
- [08 API 契约](08-API-DESIGN.md)
- [09 引擎集成方案](09-ENGINE-INTEGRATION.md)
- [10 界面与交互规范](10-UI-UX-SPECIFICATION.md)
- [11 分阶段开发计划](11-DEVELOPMENT-ROADMAP.md)
- [12 验收标准](12-ACCEPTANCE-CRITERIA.md)
- [13 决策与待验证事项](13-DECISIONS.md)
- [PROGRESS 阶段记录与验证](PROGRESS.md)
- README：本索引。

研究证据的唯一记录位置为 01；决策状态以 13 为准；进度以 PROGRESS 为准，其他文档引用而不重复维护。

新增同步质量记录查询与双语展示，运行前升级至 007_quality；结果范围与限制见 D-025。
