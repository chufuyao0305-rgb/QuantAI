# 11 — 前端页面与交互完整性专项评估

> **分析阶段**：阶段 6（只读源码深度审计）
> **核心审计对象**：`platform/frontend/src/formal/`（`routes.tsx`、`shell.tsx`、`session.tsx`、`kit.tsx`、`components.tsx`、`pages.tsx`、`pages2.tsx`、`pages3.tsx`、`pages4.tsx`、`extra.tsx`、`completion.tsx`、`modelManagement.tsx`）及 `platform/frontend/src/identity/DailyHistory.tsx`

---

## 一、前端工程总体评估

### 1.1 正向工程亮点

1. **正式前端与原型 Mock 严格物理隔离**：
   - `platform/frontend/src/formal/` 共承载 **16 个一级菜单、41 条正式路由**（见 `routes.tsx:49-123`），经静态检查未引入 `src/mock/` 下任何假数据模块，所有列表/详情/KPI/图表均经 `api()` 请求 `/api/v1/*` 真实接口。
2. **统一鉴权、CSRF、并发冲突与多标签页会话同步机制扎实**：
   - `session.tsx:59-74` 统一为写请求拉取 `/api/v1/auth/csrf`、注入 `X-CSRF-Token`、支持 `Idempotency-Key` 幂等键和 `If-Match` 乐观锁；
   - `session.tsx:136-143` 通过 `storage` 事件监听 `qa.session.changed` 实现跨标签页登录态与工作区切换同步；
   - `kit.tsx:8-51` `useLoad` Hook 统一处理 401 过期回调、竞态 `stale` 防护、无权限不发请求（避免满屏 403 报错）以及 `Loadable` 加载/错误/重试三态。
3. **高风险操作普遍配有二次确认与明确无权提示**：
   - 取消任务、删除成员、发布工作流、确认组合再平衡、全端登出、应用备份创建与恢复均使用 AntD `Popconfirm` 二次确认；
   - `components.tsx:61-79` `Guard` 组件在无权限时展示明确的角色/权限缺失说明，而非空白页。
4. **主题、语言、红涨绿跌、密度、时区偏好体系完整**：
   - `shell.tsx:348-375` 与 `pages.tsx:85-198` 支持浅/深主题、中/英双语（`zh`/`en`）、A 股红涨绿跌/国际绿涨红跌、紧凑/舒适密度、时区切换；且明确将未实现的 `HK`/`US` 市场选项置灰并说明仅覆盖 CN A 股（诚实设计）。

### 1.2 核心架构与交互短板

1. **【P1 架构债】4 个超长巨石页面文件，严重制约协作与维护**：
   - `extra.tsx`（**2,859 行**）、`pages3.tsx`（**2,545 行**）、`pages4.tsx`（**2,498 行**）、`pages2.tsx`（**1,957 行**）合计占正式前端 ~80% 代码，单文件塞入 3—15 个完全不同业务域的页面与子组件；且目录命名（`pages2/3/4`、`extra`、`completion`）呈阶段补丁堆砌痕迹。
2. **【P1 功能缺陷】个股详情页 2 个核心标签对所有真实 A 股永久失效**：
   - 详见阶段 2 发现的 `DC-02`：`extra.tsx:388, 695` `cnResearchKey(item.local_symbol)` 要求 `local_symbol` 含 `.SH/.SZ` 后缀，而后端存储为 6 位裸码 `000001`，导致**所有真实 A 股进入 `/stocks/:id` 后，财务披露标签与资讯标签永远判定为“非 A 股”或报 `NOT_CN_LISTED`**。
3. **【P1 权限错绑】全局证券搜索与核心行情页错误绑定管理员级写权限 `snapshots.manage`**：
   - `shell.tsx:199` `InstrumentSearch`、`extra.tsx:251` `MarketQuotesPage`、`extra.tsx:578` `StockDetailPage`、`pages.tsx:49` `WatchlistsPage` 全部用 `<Guard perm="snapshots.manage">` 门控；虽然 `researcher` 默认含 `snapshots.manage`，但 `viewer`（只读观察者）即使只是看行情、搜股票、看自选也会被彻底隐藏搜索框并拦截整页！
4. **【P1/P2 数据可视化与表格交互薄弱】**：
   - **图表覆盖严重不足**：整个正式前端仅 3 处使用专业金融/统计图表——`DailyHistory.tsx:62`（LightweightCharts 日线）、`StrategyResearch.tsx:47`（ECharts 回测净值）、`pages3.tsx:1040`（ECharts 回测对比）；**工作台、个股详情 K 线/技术指标/成交量/财务趋势、量化特征重要性/IC 曲线、组合持仓权重/归因、模拟账户净值曲线均无专业交互图表**（`StockDetailPage` 日线甚至退化为纯表格或极简展示）。
   - **表格排序/筛选/服务端分页普遍缺失**：除 `NewsTopicsPage`（`completion.tsx:384`）有 `sorter` 外，绝大多数核心业务表格（行情列表、策略列表、回测列表、任务列表、模拟订单/流水、选股结果）**均未配置列排序（`sorter`）**，分页多为前端 `pagination={{ pageSize: 20 }}`（全量拉取后切片），仅审计日志（`SettingsAuditPage`）、报告列表（`ReportsListPage`）和模型用量（`ModelUsage`）具备后端游标/偏移分页。
   - **所有页面都强制显示绿色 `live` 状态徽标**（`components.tsx:6-20`）：即使在页面功能被锁定在 `SYNTH_0..3` 合成股（如模拟交易、投资组合、预警规则、联合选股、量化训练）或因子页只是静态 4 条硬编码目录时，顶部仍统一标示“已接入（live）”，容易误导业务用户以为已接入真实 A 股生产能力。
5. **【P2 路由与页面复用粗糙】**：
   - `/news`、`/alerts/rules`、`/alerts/history` 三个独立菜单项全部指向同一个巨型组件 `<NewsAlertsPage />`（`routes.tsx:93-98`），且同时嵌套 `<Guard perm="news.manage"><Guard perm="alerts.manage">`（`pages4.tsx:1315-1316`），导致只有单边权限的用户连资讯都看不了。
   - `/market/watchlists`（`pages.tsx:15-76`）实际只是把 `DailyHistory` 快照查看组件包了一层，**没有真正的“自选股分组管理、添加/移除/排序、自选实时涨跌监控”功能**。

---

## 二、41 条正式路由交互完整性抽样核查矩阵

| 页面分组 | 路由 | 真实接口联通 | 加载/错误/空态 | 筛选/排序/分页 | 保存/导出/刷新 | 发现问题 |
| --- | --- | --- | --- | --- | --- | --- |
| **综合工作台** | `/dashboard` | ✅ 联通健康/摘要接口 | ✅ | 无图表/无快捷筛选 | ✅ 刷新 | 仅静态 KPI 卡片与链接，缺市场概览/策略净值/预警概览图表 |
| **市场行情** | `/market/quotes`、`/market/watchlists`、`/stocks/:id` | ✅（但个股财报/资讯因 `DC-02` 失效） | ✅ | 仅市场下拉+前端分页，无列排序 | ✅ 刷新，缺自选分组增删 | `snapshots.manage` 拦阻 `viewer`；自选页实为历史快照页；个股页缺 K 线与技术指标图 |
| **智能选股** | `/screening/rules`、`/screening/joint`、`/screening/runs/:id` | ✅ | ✅ | 前端分页，无列排序 | ✅ JSON 导出 | 仅支持 2 个动量/成交量参数或合成股联合选股 |
| **AI 投研** | `/ai-research/new`、`/runs`、`/runs/:id`、`/workflows` | ✅ | ✅ | 列表无筛选/排序 | ✅ 取消/导出/版本发布 | 新建页仅选已存在单股快照，不能直接输股票代码发起研究；无流式进度展示（需手动/轮询刷新） |
| **量化研究** | `/quant/datasets`、`/factors`、`/experiments`、`/models` | ✅ | ✅ | 前端分页，无排序 | ✅ JSON 导出 | `/quant/factors` 仅展示 4 个只读硬编码特征；无因子回测/IC 图表 |
| **策略与回测** | `/strategies*`、`/backtests*` | ✅ | ✅ | 前端分页，无排序 | ✅ JSON 导出、多回测对比图 | PIT 回测结果与普通回测详情未统一到 `BacktestDetailPage` 对比生态；不支持导出 PDF/Markdown 报告 |
| **组合与模拟** | `/portfolios*`、`/paper/*` | ✅ | ✅ | 前端分页，无排序 | ✅ 确认下单、JSON 导出 | 全链路硬编码 `SYNTH_0..3`，前端无真实 A 股代码输入与持仓收益图 |
| **资讯与预警** | `/news`、`/news/topics`、`/alerts/*` | ✅ | ✅ | `NewsTopicsPage` 有排序；其余无排序 | ✅ JSON 导出 | 3 个菜单共用同一页面且双重权限嵌套；预警绑定合成模拟账户 |
| **AI/数据/任务/系统管理** | `/ai-admin/*`、`/data/*`、`/tasks*`、`/settings/*` | ✅ | ✅ | 审计/用量有后端分页与筛选 | ✅ 开关/预算/调度/成员/备份恢复 | `TaskSchedulesPage` 允许非 `admin` 保存却永远不派发（后端硬编码 `m.role='admin'`）；设置页偏好仅存 `localStorage`，不跨设备同步 |

---

## 三、交互与工程改进建议（P1—P2）

1. **修复 P0/P1 交互缺陷**：
   - 修复 `cnResearchKey` 与后端 `local_symbol` 规范键（解决个股财报与资讯失效）；
   - 将行情、个股、搜索、自选的权限拆分为只读权限（如 `market.read`），向 `viewer` 开放只读浏览；
   - 拆分 `/news` 与 `/alerts/*` 页面与权限守卫；
   - 明确在 UI 徽标上区分“真实 A 股已接入”与“合成演示/实验态”，避免用统一 `live` 标签混淆业务预期。
2. **拆分巨石页面文件**：按业务域重组 `src/formal/features/{market,screening,ai,quant,strategy,backtest,portfolio,paper,news,alerts,data,tasks,admin}/`，控制单文件 ≤ 350 行。
3. **补齐专业投研交互组件**：
   - 个股详情页接入真正可交互 K 线 + 成交量 + MA/MACD/RSI/BOLL 副图（可复用 `src/components/price-chart.tsx` 与 `charts.tsx`）；
   - 自选股页重构为真实分组管理 + 实时涨跌幅表格 + 一键发起 AI 研究/加预警；
   - AI 运行与长任务接入 SSE/WebSocket 实时流式状态推送；
   - 核心表格补齐列排序、状态/时间筛选、CSV/Markdown 导出与服务端分页。
