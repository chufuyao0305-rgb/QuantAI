# QuantAI 本机开发

> 首次安装、能力清单、已知限制与网页备份/新库恢复步骤，请先阅读 [测试版使用手册与首次启动指引](docs/BETA-USER-GUIDE.md)。

前端与后端为独立工程；正式应用为默认首页，Mock原型独立保留。

```text
platform/
  frontend/       React、Vite、前端依赖与浏览器测试
  backend/        FastAPI、Worker、迁移与后端测试
  docs/           设计、执行清单与开发记录
  experiments/    隔离引擎实验
  .tmp/           本机虚拟环境与临时验收产物（不提交）
```

## 前端

在 `platform/frontend` 运行：

```powershell
npm ci
npm run dev
npm run typecheck
npm run build
```

- 正式应用：`/`（`index.html`），连接真实本机后端。
- Mock原型：`/prototype.html#/dashboard`，页面与数据明确标识演示。
- 旧工作区地址：`/workspace.html`，保留兼容。
- 构建产物：`frontend/dist/`。部署静态根目录指向此目录。

正式登录使用Secure Cookie；本机联调需先从platform执行 `. ./backend/dev-https.ps1`，再 `npm --prefix frontend run dev`。该脚本仅生成进程内临时开发证书；不要用于生产。

## 后端

从platform执行（先按backend/README.md配置本机数据库、Redis及环境变量）：

```powershell
.tmp/m1/Scripts/python -m uvicorn app:app --app-dir backend --port 8191 --no-proxy-headers
```

前端Vite代理 `/api/v1` 到 `http://127.0.0.1:8191`；Worker与协调器独立启动，见backend/README.md。凭据保留在backend本机忽略配置中，不迁入frontend或构建目录。

## 验证

从platform运行 `./backend/check.ps1 -SyntheticOnly`，脚本自动进入frontend执行正式工作区浏览器验证，默认不测容量。原型浏览器测试在frontend运行 `npm run test:e2e`。旧文档中platform根目录直接运行npm的描述，以本说明为准。历史验证记录保留原路径，不代表当前启动路径。

## M2 本机合成研究使用路径

管理员在数据源配置导入48会话合成研究样本，任务完成后刷新研究输入；配置离线模型和预算，再按“选股证据快照→候选研究→预检与提交→报告→创建策略→回测”操作。报告与回测均可打开原股票证据详情和导出JSON。研究员可研究和回测，策略创建保留管理员权限。所有结果均限合成探索，严格模式不可用。

Qlib使用独立`.venv-m0-qlib/Scripts/python.exe`及只读`../references/qlib/scripts/dump_bin.py`，准备方式与锁定依赖见[引擎环境说明](experiments/m0/README.md)。后端通用requirements不包含该独立环境；新机器需先准备它，集中验收包含真实本机Qlib调用。运行前用后端既有方式执行`alembic upgrade head`（当前最新迁移为 `045_alert_schedules`）。

阶段验收与范围见[M2结算](docs/M2-CLOSEOUT.md)，不由本机合成结果推断真实模型、行情或生产上线已验证。

后端/恢复验收已通过且仅复验前端时，可用`./backend/check.ps1 -SyntheticOnly -BrowserOnly`；它仍创建隔离数据库、迁移和真实Worker，执行完整浏览器流程并清理。可配合`-BrowserPattern`定位场景；不能与`-ApiOnly`或`-Capacity`混用。

## 本机真实日线演示

在已绑定智兔的本机工作区，通过数据源配置手动同步 `000001.SZ`，再打开「历史行情与股票详情」。选定智兔快照、日期范围和价格口径后，可以导出真实行情证据报告 JSON。报告包含当前选中范围的日线、快照 ID、校验摘要、来源、采集时间和原快照限制。重新打开时选择同一快照版本即可核对；导出的 JSON 可离线查看。这个入口生成行情证据报告，报告的 `analysis_mode` 为 `evidence_only`。

API 进程显式设置 `QUANTAI_LIVE_MODELS_ENABLED=1` 和 `DEEPSEEK_API_KEY` 后，可在同一窗口点击「用 DeepSeek 分析」。确认后向 DeepSeek 发送最多八条选中日线及其证券代码和价格口径。页面显示模型解读和响应中的实际 Token 用量，可下载报告 JSON。该入口使用下文的首轮 10 元共享预算，失败后由用户决定是否再次调用。结果保存在当前页面和已下载的 JSON 文件中。

## TradingAgents 真实模型

升级数据库到 `033_live_model_calls` 后，为 API 和 Worker 设置 `QUANTAI_TRADINGAGENTS_LIVE_ENABLED=1` 和服务端 `DEEPSEEK_API_KEY`。在「AI 研究 → 新建」或「联合选股」里选择 DeepSeek Flash、预检并提交。单股研究使用所选快照中截至研究日期的日线。联合选股使用已登记预测中入选候选的行情证据，现有股票池仍为合成股票池，模型解读随候选结果保存。

单股研究、联合选股和历史行情手动分析共用数据库中的 **20 元/上海自然月** 共享预算（旧文档中的首轮 10 元上限已更新）。每个任务或手动分析请求最多发出一次模型调用。请求前按 DeepSeek Flash 峰值未缓存输入定价和输出上限预留费用，取得有效 Token 用量后按峰值费率重算。发生超时、取消或缺少有效用量时保留预留额，以覆盖服务商可能已经计费的情况。报告中的金额是峰值估算，账号实际扣款以 DeepSeek 账单为准。原有手动行情分析由自己的启用开关控制。

## M5-A 本机发布与维护

本机发布目标为 Windows x64、CPython 3.12.10 和 Node.js 22.20.0。先构建 frontend，并准备两套锁定 wheelhouse 和已验证的 Node 引擎制品。以下命令从 platform 执行，路径按实际发布目录替换。

```powershell
$python = '.tmp/m1/Scripts/python.exe'
$release = '.tmp/m5a-release-032'
& $python backend/release_bundle.py create $release --api-wheels .tmp/m5a-wheelhouse/api --qlib-wheels .tmp/m5a-wheelhouse/qlib
& $python backend/release_bundle.py verify $release
& $python backend/release_bundle.py install $release
```

发布目录须为全新目录。离线安装分别创建 API 与 Qlib 的 venv。将现有后端配置中所需的数据库、Redis、HTTPS Origin 和 artifact 路径配置到发布目录之外，再用发布包内的 platform/run.ps1 运行。

```powershell
$run = Join-Path $release 'platform/run.ps1'
& $run doctor -Config $config
& $run start -Config $config
& $run status
& $run diagnose -Config $config
& $run retention-preview -Config $config -Backup $backupRoot
& $run stop
```

首次部署先迁移专用空数据库。已有数据库升级时先用 plan 读取并核对源版本、数据库绑定、目标发布和计划摘要。停掉托管运行及其他数据库客户端，确认任务结束后重新生成计划，再执行升级。Backup 指向新的备份目录。失败时检查退出状态及已生成的备份。

```powershell
& $run plan -Config $config -Release $release -Artifacts $artifactRoot
& $run upgrade -Config $config -Release $release -Artifacts $artifactRoot -PlanSha256 $planSha256 -Backup $backup -Container $container
& $run restore -Config $config -Release $oldRelease -Artifacts $newArtifactRoot -Backup $backup -Container $container -SourceBinding $sourceBinding -NewDatabase $newDatabase
```

恢复需要与备份源版本兼容的发布包、全新数据库名和 artifact 路径。独立验收脚本为 backend/check-maintenance.ps1 与 backend/check-m5a.ps1，后者可添加 -Browser、-Capacity 和 -Faults。两个脚本默认共用测试端口。并行验收时，为发布验收脚本指定独立的 -WebPort 和 -ApiPort。完成情况见 [M5-A 清单](docs/M5-A-REMAINING.md)。
