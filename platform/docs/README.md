# QuantAI 规划与设计文档

依据：[建设任务书](../../docs/QuantAI-建设任务书.md)。本目录记录设计，不代表产品已实现。

## 当前交付

2026-12-17：**本机个人测试版发布候选（RC-045）已收口**：[测试版发布计划](BETA-RELEASE-PLAN.md) B-01 至 B-13 全部完成，详见 [发布说明与回退步骤](BETA-RELEASE-NOTES.md)、[使用手册与首次启动指引](BETA-USER-GUIDE.md) 及 [功能缺口矩阵](BETA-FUNCTION-MATRIX.md)。

2026-12-15：M5-A 本机发布工程验收通过。032 发布快照支持独立离线安装、回环 HTTPS 托管启停、事务升级和新库恢复。验收证据见 [M5-A 清单](M5-A-REMAINING.md)，操作步骤见 [本机发布与维护手册](../README.md#m5-a-本机发布与维护)。

2026-12-15：M4-C合成资讯/规则预警/独立站内通知及双语页面已在本机范围实现并验收。后端全量268 passed、收口专项26 passed、正式浏览器14 passed，031迁移/75表恢复/Redis故障通过，见[M4-C清单](M4-C-REMAINING.md)和[交付结算](M4-C-CLOSEOUT.md)。常驻库未升级，启用前备份并迁移至031；不进入M5，下文M4-B/A为历史阶段。

2026-12-15：M4-B组合/目标权重版本、冻结建议、显式确认模拟委托与来源/双语页面已在本机合成范围实现并验收。后端245 passed（含18项M4-B专项）、正式浏览器13 passed，030迁移/64表恢复/Redis故障通过。见[M4-B清单](M4-B-REMAINING.md)和[交付结算](M4-B-CLOSEOUT.md)。常驻库未升级，启用前备份并迁移至030；不自动进入M4-C，下面M4-A/M3-C为历史阶段。

2026-12-15：M4-A模拟规则/虚拟账户/委托撮合/批次账本/双语页面已在本机合成范围实现并验收：后端全量226 passed、追加核对后专项25 passed、正式浏览器12 passed；029迁移/59表恢复/Redis故障通过。见[M4-A清单](M4-A-REMAINING.md)与[交付结算](M4-A-CLOSEOUT.md)。下面M3-C为历史已验收阶段；常驻库未升级，启用前备份并迁移至029，不自动进入M4-B/C。

2026-12-14当前阶段：M3-C本机合成联合选股实现与验收完成（后端全量201 passed、追加修复后专项18 passed、正式浏览器11 passed），保留M3-A/B既有闭环。AI为固定离线响应契约，下游是不可执行策略草稿。常驻库未升级，启用前按结算备份并迁移至028：

- [M3-C开发与验收清单](M3-C-REMAINING.md)
- [M3-C阶段结算与验证证据](M3-C-CLOSEOUT.md)

- [M3-B正式开发交接书](CLAUDE-M3-B-HANDOFF.md)
- [M3-B开发与验收清单](M3-B-REMAINING.md)
- [M3-B阶段结算与验证证据](M3-B-CLOSEOUT.md)
- [M3-A历史结算](M3-A-CLOSEOUT.md)

后文M1/M2交付说明保留为历史阶段索引，最新状态以PROGRESS和各阶段结算为准。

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

- [M2 本机合成探索阶段结算](M2-CLOSEOUT.md)
- [M2 固定收口清单与历史记录](M2-REMAINING.md)
