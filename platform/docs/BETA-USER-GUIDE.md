# QuantAI 测试版使用手册与首次启动指引

> 适用范围：本机个人测试版（数据库迁移至 `045_alert_schedules`）。仅供个人研究与评估，不构成投资建议，不含真实券商交易接口，公开抓取数据不得再分发或商用。

---

## 1. 能力清单与配置边界

### 1.1 默认可用能力（启动本机服务后即可使用）

| 模块 | 能力说明 |
| --- | --- |
| 身份与权限 | 本机账号登录（Secure Cookie）、多工作区切换、`admin / researcher / viewer` 角色隔离、管理员本机创建账号并加入当前工作区（`POST /api/v1/users`，含审计） |
| 市场与自选 | 证券目录检索、已导入快照的日线查看、自选分组与备注、个股详情六标签（行情、财务披露、资讯、量化、AI 研究、报告） |
| 选股与量化 | 条件选股、联合选股、数据集/因子/实验训练/模型预测、策略中心（`close_momentum` 与 `valuation_value`） |
| 回测中心 | 规则基线（合成）、Qlib（合成探索，需独立 Qlib Python 3.11 环境）、时点回测（PIT，基于工作区时点数据集） |
| 组合与模拟交易 | 投资组合与目标权重、调仓建议与显式确认模拟委托、虚拟账户、委托与成交、结算账本 |
| 资讯、预警与调度 | 公开资讯手动/定时导入、主题与情绪归类、预警规则与站内触发历史、`alert_evaluate` 有界定时评估（单次最多 10 条活跃规则） |
| 任务与系统管理 | 任务中心与节点步骤追踪（非终态自动刷新）、审计与健康检查、界面偏好（主题/语言/涨跌配色/密度/显示时区/默认市场与区间，保存在本机浏览器） |

### 1.2 默认禁用或受限的能力（需显式配置或本版未接入）

| 能力 | 当前状态 | 启用条件 / 说明 |
| --- | --- | --- |
| DeepSeek 在线分析与证据报告 | 默认关闭（离线模拟） | 需在服务端设置 `DEEPSEEK_API_KEY` 及对应开关（`QUANTAI_LIVE_MODELS_ENABLED=1`、`QUANTAI_TRADINGAGENTS_LIVE_ENABLED=1`）；仅内置 v2 工作流支持在线模式，自定义图仅离线；全工作区共享 **20 元/上海自然月** 硬预算上限 |
| 智兔实时行情 / 在线日线 | 按需调用 | 需配置本机 `ZHITU_API_TOKEN`（仅保存在本机忽略配置，不进前端或仓库）；按需单次读取，不轮询、不重试 |
| 网页应用备份与演练备份 | 默认未配置（页面显示禁用原因） | 需设置对应环境变量与具备隔离标签的 PostgreSQL 容器，详见第 4 节 |
| 外部预警通知（邮件 / Webhook） | 未实现 | 预警仅支持站内投递 |
| 港股 / 美股市场 | 未接入 | 偏好页中 HK/US 选项禁用，仅 CN（A 股）可选 |
| 成员邮件邀请 | 未实现 | 本版由管理员在「系统管理 → 成员与角色」通过本机创建账号替代 |

---

## 2. 首次启动指引（本机开发与测试）

### 2.1 前置环境

- 操作系统：Windows x64
- Python：CPython 3.12（后端虚拟环境 `platform/.tmp/m1`）；如需 Qlib / baostock 估值历史，另需独立 Python 3.11 Qlib 环境（见 `platform/experiments/m0/README.md`）
- Node.js：22.x（前端依赖位于 `platform/frontend`）
- Docker：运行 PostgreSQL 16 与 Redis 7

### 2.2 安装依赖与初始化数据库

在仓库 `platform/` 目录下执行：

```powershell
# 1. 前端依赖
npm --prefix frontend ci

# 2. 配置后端环境变量（数据库、Redis、HTTPS Origin、产物目录）
# 至少需要：
#   QUANTAI_DATABASE_URL=postgresql+psycopg://postgres:<密码>@127.0.0.1:<端口>/<库名>
#   QUANTAI_BROKER_URL=redis://127.0.0.1:<端口>/0
#   QUANTAI_ORIGIN=https://127.0.0.1:5173
#   QUANTAI_ARTIFACT_ROOT=<非前端/源码目录的绝对路径>

# 3. 执行数据库迁移至最新（045_alert_schedules）
.tmp/m1/Scripts/python.exe -m alembic -c backend/alembic.ini upgrade head

# 4. 创建首个管理员账号与工作区（密码 12–256 位）
.tmp/m1/Scripts/python.exe backend/bootstrap.py local-admin "Personal Research"
```

### 2.3 启动服务

分别在终端中启动（均从 `platform/` 目录）：

1. **后端 API**：
   ```powershell
   .tmp/m1/Scripts/python.exe -m uvicorn app:app --app-dir backend --port 8191 --no-proxy-headers
   ```
2. **任务 Worker 与协调器**：按 `platform/backend/README.md` 启动 Celery Worker 与调度协调器（不启动时仪表盘与审计页会显示「服务未就绪」）。
3. **前端 HTTPS 开发服务**（正式登录使用 Secure Cookie，必须通过 HTTPS 访问）：
   ```powershell
   . ./backend/dev-https.ps1
   npm --prefix frontend run dev
   ```
4. 浏览器打开 `https://127.0.0.1:5173/`，使用 `bootstrap.py` 创建的管理员账号登录。

---

## 3. 核心业务操作路径

### 3.1 导入数据
- **合成研究样本**：进入「数据中心 → 数据源」，导入本地合成日线样本；任务完成后在「行情列表」与「研究输入」可见。
- **时点数据集（PIT）**：在「回测中心 → 新建回测」选择「时点回测（智兔）」，填写 A 股代码（如 `000001.SZ`）与起止日期并点击「准备」，等待 `pit_prepare` 任务完成。
- **公开资讯**：在「资讯与舆情」手动导入，或在「任务中心 → 调度计划」启用 `news_import`。

### 3.2 研究与 AI 分析
- 在「市场行情 → 行情列表」点击证券进入个股详情，可查看日线、财务披露（读取工作区最新含该证券的时点数据集）、精确匹配的资讯、量化与研究报告。
- 在「AI 投研中心 → 新建分析」选择研究输入、工作流版本与模型，先「预检」再「提交」；在运行详情页可查看各节点步骤与开始/结束时间（非终态每 3 秒自动刷新）。

### 3.3 策略与回测
- 在「策略中心」创建策略（`close_momentum` 支持基线/Qlib/PIT；`valuation_value` 仅支持 PIT 引擎）。
- 从策略详情点击「发起回测」，或在「回测中心 → 新建回测」选择策略、引擎与（若为 PIT）时点数据集，提交后在详情页核对模式提示、限制条款与溯源证据。

### 3.4 预警调度与偏好设置
- 在「监控预警 → 预警规则」创建并启用规则；在「任务中心 → 调度计划」为「规则预警自动评估」选择有效虚拟账户、保存参数并启用。调度按 **UTC** 触发，列表中的上次/下次运行时间按偏好页设定的显示时区格式化。
- 在「系统管理 → 偏好」调整主题、语言、涨跌配色、表格密度、显示时区与默认区间（保存在本机浏览器，刷新保留）。

---

## 4. 网页备份配置、创建与新库恢复

「系统管理 → 备份恢复」页默认展示两类能力的启用状态，未配置时明确提示原因，不会静默失败。

### 4.1 演练备份（Backup Rehearsal）

用于在隔离资源上验证 `pg_dump` / `pg_restore` 链路。API 进程需配置：
- `QUANTAI_BACKUP_REHEARSAL_CONTAINER`：64 位 Docker 容器 ID，且该容器必须带有标签 `quantai.backup-rehearsal=isolated`。
- `QUANTAI_BACKUP_REHEARSAL_ROOT`（可选）：演练备份目录；未设置时默认使用 `<QUANTAI_ARTIFACT_ROOT>-drills`。

### 4.2 整库应用备份（Application Backup）

用于创建真实数据库与产物目录的整包备份，以及恢复到**全新数据库与新目录**。API 进程需配置：
- `QUANTAI_APPLICATION_BACKUP_CONTAINER`：64 位 PostgreSQL Docker 容器 ID。
- `QUANTAI_APPLICATION_BACKUP_ROOT`：备份存储目录，**不得**与 `QUANTAI_ARTIFACT_ROOT` 相同或存在父子包含关系（否则报 `BACKUP_STORAGE_OVERLAPS_ARTIFACTS`）。
- `QUANTAI_APPLICATION_BACKUP_OPERATOR`：允许执行备份/恢复的管理员登录名（必须与当前登录用户 `login` 完全一致）。

### 4.3 创建与新库恢复注意事项

1. 配置生效并重启 API 后，以匹配 `QUANTAI_APPLICATION_BACKUP_OPERATOR` 的管理员身份登录，打开「系统管理 → 备份恢复」。
2. 点击创建应用备份，等待备份记录生成并核对摘要。
3. 点击「恢复」并指定**全新数据库名**与**全新文件目录**，系统将把备份内容恢复至该新库与新目录。
4. **重要声明（不自动切流）**：恢复操作**仅写入新数据库与新目录，不会自动修改当前运行服务的 `QUANTAI_DATABASE_URL`、`QUANTAI_ARTIFACT_ROOT` 或切换线上流量**。如需切换到恢复后的库，必须手动停止 API/Worker/协调器、更新配置指向新库与新目录、核对迁移版本后再重启服务。
5. 命令行离线发布包的升级与恢复步骤另见 `platform/README.md` 中的「M5-A 本机发布与维护」。

---

## 5. 已知限制与回退须知

- **调度派发角色范围**：定时调度派发仅对工作区 `admin` 执行（`researcher` 保存的调度不会自动派发）。
- **模拟委托反向追溯**：模拟委托列表暂不支持直接跳转回来源调仓计划。
- **资讯主题跳转分析**：资讯主题页暂未提供「发起分析」直达入口（主题代码与分析输入标识尚未统一）。
- **迁移 `045_alert_schedules` 回退**：执行 `alembic downgrade 044_task_progress` 时，会删除 `kind='alert_evaluate'` 的调度配置行，但**不会删除**历史评估、预警与投递记录；回退前请知悉调度配置需在重新升级后重新配置。
- **完整缺口与核对记录**：见 `platform/docs/BETA-FUNCTION-MATRIX.md`。
