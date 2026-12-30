# 智能选股 P0 / P1 验收报告

日期：2026-12-30（Asia/Shanghai）  
范围：`platform/` 正式智能选股。P2 / P3 未实施。  
基线：本地 `main` `4592dc3` 工作区，保留他人未提交改动。未提交、未推送、未改常驻库、未部署。

## 结论

P0 评分与输入契约、P1 工作台与研究流程已按任务书落地。新工作台默认显式发送 `min_factor_coverage=1.0`；旧调用省略该字段仍走 `legacy_renormalize_v1`。预览与正式任务共用 `execute_cross_section_detailed`。联合选股继续读取原始 `composite_score`。

构造样例、隔离库 API、正式页浏览器和本地记录行情湖上的真实引擎运行已分别验证，不能互相替代。

## 变更文件

后端：

- `backend/screens.py`：权重/区间/覆盖率校验、覆盖率门槛排序、预览与结果 schema v4、溯源
- `backend/test_screening_p0.py`：构造样例与契约用例
- `backend/test_screens.py`：非法输入不落库、旧请求幂等哈希
- `backend/check.ps1`：阶段回归入口纳入 `test_screening_p0.py`（同文件中其他测试名来自工作区既有未提交改动）

前端：

- `frontend/src/formal/features/screening/screening-contract.ts`
- `frontend/src/formal/features/screening/screening-messages.ts`
- `frontend/src/formal/features/screening/cross-section-panel.tsx`
- `frontend/src/formal/features/screening/rules.tsx`
- `frontend/src/formal/features/screening/run-detail.tsx`
- `frontend/src/formal/features/screening/joint.tsx`
- `frontend/src/formal/features/screening/joint-controller.ts`
- `frontend/src/formal/messages.ts`
- `frontend/identity-tests/screening-p0.spec.ts`
- `frontend/identity-tests/screening-p1.spec.ts`
- `frontend/identity-tests/login.spec.ts`：旧单快照入口改为先展开次级区域

未新增数据库表。未改 `joint_screens._screen_task_frozen` 的原始综合分口径。

## 接口差异

| 项目 | 旧行为 | 现行为 |
| --- | --- | --- |
| `factor_weights` | 全零可通过 | 显式空、未知因子、非有限值、全零拒绝；单零和负权重仍合法；省略仍默认 `return_20=1.0` |
| 区间 | 颠倒上下限可能漏检 | 最小值大于最大值时预览和提交均 422 |
| `min_factor_coverage` | 无此字段 | 可选，范围 `[0,1]`。省略保持旧哈希和旧覆盖率口径 |
| 预览/结果计数 | `matched_count`、`total` | 新增 `eligible_count`、`coverage_excluded_count`；`matched_count` 仍表示硬条件命中 |
| 结果版本 | 横截面旧 schema | 新结果 `schema_version=4`，含 `scoring_policy`、`data_provenance`、`funnel`、因子明细 |
| 动态湖 | 只记录日期 | `data_frozen=false`，文案标明未冻结 |

旧结果缺新字段时，页面显示“未记录”，不重算历史任务。

## 测试命令与结果

均在隔离 Docker PostgreSQL `qa_test` + Redis 或本地夹具上执行。模型调用走本机 DeepSeek 替身。未访问供应商，未使用常驻库。

1. 构造数据 / 本地湖夹具  
   `python -m pytest -q test_screening_p0.py test_screening_p2.py test_pit_lake_and_screens.py`  
   **30 passed**

2. 隔离集成：选股 API + 联合选股  
   `python -m pytest -q test_screens.py test_joint_screens.py`  
   需 loopback `deepseek_test_double.py`。  
   **25 passed**

3. 前端  
   `npm run typecheck` 退出 0  
   `npm run build` 退出 0

4. 原型回归  
   `npm run test:e2e -- e2e/04-screening-ai.spec.ts`  
   **5 passed**

5. 正式页  
   `backend/check.ps1 -BrowserOnly -BrowserPattern 'formal screening'`  
   **2 passed**：工作台校验/模板/迟到预览；旧入口、记录行情湖真实横截面、候选展开、联合选股跳转。

任务书构造样例（A/B/C，权重 PE -0.45、PB -0.25、20 日收益 +0.30）：

- 默认 100%：命中 3，达标 2，剔除 1，顺序 A、C
- 放宽至 75%：顺序 B、A、C，B 标明 PB 缺失
- 门槛 75.01%：B 剔除
- 全因子缺失且门槛 0：不进入排名

正式页真实引擎（身份种子写入的 5 只记录日线，证据日期 2024-12-31）：扫描 5 → 硬条件命中 5 → 覆盖达标 5 → 最终入选 5。页面标明本地湖有限样本，并提示动态湖未冻结。该结果只证明当前规则在该样本上的排序，不是收益结论。

## 三种状态的复现步骤

默认配置：

1. 登录正式页，打开 `/#/screening/rules`
2. 确认“因子覆盖率门槛”为 100，“剔除已知非正 PE/PB”可见
3. 页面显示本地覆盖数量和实际截止日，并写明不是全市场承诺

低覆盖率警告：

1. 将覆盖率改为 75
2. 出现警告：缺失因子不记为 0，综合分按有效权重重新归一
3. 重置后恢复 100

候选详情：

1. 清空 PE 区间，覆盖率 75，仅保留 `return_20`
2. 预览后开始选股，打开运行详情
3. 展开候选行，核對原始值、标准分、方向、配置权重、有效权重、单项贡献和缺失原因
4. 点“送入 AI 联合评审”只预填来源任务，不自动发起外部分析

## 未完成项

- P2 / P3：自然语言选股、AI 联合评价拆分、历史验证、我的选股、定时选股。按授权暂缓。
- 未新增“我的策略”持久化表。运行记录支持查看规则和复用配置。
- 覆盖率 100% 默认值是产品选择，未经历史收益验证。
- 本机未挂载全市场 5 年估值/财报湖，正式页浏览器验收使用身份种子中的 5 只记录日线，不是全市场扫描。
- `login.spec.ts` 的 M2 全链路在 `/data/sources` 找不到“导入48会话合成研究样本”。当前数据中心页已改为来源目录，失败发生在进入选股页之前，与本次选股改动无关。选股旧入口已改由 `screening-p1.spec.ts` 通过既有 `data-syncs` 接口准备样本后覆盖。

## 风险与回退

- 新工作台默认 100% 覆盖率会改变新提交任务的排名；省略该字段的旧 API 调用保持原口径。
- 动态数据湖结果不可当作冻结快照。需要复现时应改用冻结 PIT 数据集。
- 展示分四舍五入不参与联合选股融合。
- 回退：恢复上述选股文件，并从 `check.ps1` 去掉 `test_screening_p0.py`。无需数据库降级。旧任务结果仍按已存 payload 只读打开。
