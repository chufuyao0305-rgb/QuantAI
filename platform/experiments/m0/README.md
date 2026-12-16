# M0 实验

工作目录为 `platform`。这些脚本不属于正式后端，不将实验通过等同于 M0 整体通过。

## TradingAgents-CN 本机个人评估

用户已确定本项用途为本机个人评估。固定提交 `7f7afac61695d599edb7b579af004c236d940aa2` 的原始根许可随本地副本保留。准备一个空的 `.tmp/m0-cn-workflow/` 后，在 `platform` 运行以下命令。

```powershell
$cnEval = New-Item -ItemType Directory -Force .tmp/m0-cn-workflow
$cnArchive = Join-Path $cnEval.FullName source.tar
git -C ../references/TradingAgents-CN archive --format=tar --output=$cnArchive 7f7afac61695d599edb7b579af004c236d940aa2 LICENSE app core tradingagents
python -c 'import sys, tarfile; source=tarfile.open(sys.argv[1]); source.extractall(sys.argv[2], filter="data"); source.close()' $cnArchive (Join-Path $cnEval.FullName source-core-7f7afac6)
python -m venv (Join-Path $cnEval.FullName venv)
.tmp/m0-cn-workflow/venv/Scripts/python.exe -m pip install --index-url https://pypi.org/simple -r experiments/m0/requirements-cn-workflow-win-py312.lock.txt
.tmp/m0-cn-workflow/venv/Scripts/python.exe -m pip check
.tmp/m0-cn-workflow/venv/Scripts/python.exe -X utf8 -I -B experiments/m0/verify_cn_workflow.py
```

准备阶段需要下载依赖。验证脚本从固定副本运行实际 WorkflowEngine 和 LangGraph。输入为固定控制图和虚构证券，报告、节点失败及等待由本地叶节点替身提供。进程移除继承的服务凭据，实际运行的网络与外部命令调用由审计钩子拦截，结果写入本地 `runs/<uuid>/verification.json`。运行包含依赖缺失时回落的代码配置路径，覆盖图验证、原生控制节点、流式事件、报告清单、失败以及两种取消方式。

实际发现普通进度回调异常会被上游吞掉，无法用于可靠取消。显式取消外层任务时，异步叶节点已清理且无成功产物，但上游执行记录仍显示 `running`。报告明确标记 `native_cancel_contract_ready=false`。完整 CN 服务、真实模型、金融数据、数据库与线程节点强制停止留待后续验证。团队、商业与分发仍按 D-001 的许可范围处理。

## Qlib 模型预测回测闭环

```powershell
.venv-m0-qlib/Scripts/python.exe -B experiments/m0/verify_qlib_model_backtest.py
.venv-m0-qlib/Scripts/python.exe -B -m unittest discover -s experiments/m0 -p 'test_*.py'
```

依赖下述隔离量化环境。读取版本化合成日线后，按时间分段剔除跨界标签，标准化仅拟合训练段，验证用于 LightGBM 早停。预测使用只含特征的 DatasetH，测试标签在回测完成后写到独立评价文件。标签是下一会话开盘至收盘收益，分数用于排序。

Qlib 回测从 `predictions.parquet` 读回分数，核对快照、模型、特征版本和信号可得时间。记录每笔订单实际使用的上一会话分数，核对次会话开盘成交、费用、现金和权益。脚本用固定种子独立训练并回放两次，核对模型散列、预测、订单及曲线。结果保存在 `.tmp/m0-qlib-model-backtest/runs/<uuid>/`，含两次产物、`verification.json` 和 MLflow recorder 引用。运行失败时不写成功报告。`--mode strict` 会在读取快照前拒绝。样本与结果均用于工程验证。

### Python 3.11 量化备选环境

使用 Astral [20261211 发布资产](https://github.com/astral-sh/python-build-standalone/releases/expanded_assets/20261211) 的 `cpython-3.11.18+20261211-x86_64-pc-windows-msvc-install_only_stripped.tar.gz`，SHA-256 为 `75454ad2bff6ccd362b42fef35fce26edcd49716d8df47fb68ef0161c579da91`。文件验证后解压至 `.tmp/m0-runtime/portable311/`。环境及依赖都在工作区内。

```powershell
.tmp/m0-runtime/portable311/python/python.exe -m venv .tmp/m0-runtime/venv-qlib311
.tmp/m0-runtime/venv-qlib311/Scripts/python.exe -m pip install --index-url https://pypi.org/simple -r experiments/m0/requirements-qlib-win-py311.lock.txt
.tmp/m0-runtime/venv-qlib311/Scripts/python.exe -m pip check
.tmp/m0-runtime/venv-qlib311/Scripts/python.exe -B experiments/m0/verify_qlib_model_backtest.py
```

模型和规则回测验证报告根据实际解释器版本记录对应的依赖锁 SHA-256。Python 3.11 使用兼容的 scikit-learn 版本，Windows 兼容性结果仅覆盖冻结的实验依赖与固定样例，正式部署版本另行确定。

## TradingAgents 离线事件与取消

在 `platform` 目录，以 Node 22 和上游锁文件准备隔离构建。npm 安装需要访问官方仓库或已填充的本地缓存。以下命令用于首次准备干净目录。

```powershell
$engine = New-Item -ItemType Directory -Path .tmp/m0-tradingagents/locked-14413379
git -C ../references/TradingAgents archive --format=tar --output="$($engine.FullName)/source.tar" 1441337941cfca71085719daa1997cb3a4335694
tar -xf "$($engine.FullName)/source.tar" -C $engine.FullName
Push-Location $engine.FullName
npm ci --ignore-scripts --no-audit --no-fund --registry https://registry.npmjs.org/ --cache ../npm-cache
npm run build
Pop-Location
```

运行 `node experiments/m0/verify_tradingagents.mjs`。脚本注入固定的 OpenAI 兼容 SSE 响应，禁用实际数据 Provider 和全局 fetch。实际引擎执行流式文本、算术工具、事件队列、失败、触顶和取消。对 `runHeadless` 注入输出回调模拟写失败，验证该路径终止模型响应并返回失败码。程序入口和进程内 JSONL 合计 10 个用例，详细断言见脚本。

每次通过后在 `.tmp/m0-tradingagents/runs/<uuid>/` 写入 `events.json` 和 `verification.json`。两次运行的事件计数和状态可比较，会话 ID 由引擎生成。这个实验覆盖上游实际运行与规定的本地状态，不包含云模型、CN、正式 Worker 进程、SSE 或任务数据库。见 PROGRESS / D-013。

## 智兔真实历史日线与版本化转换

构建产物复现：在仓库根目录运行 `python platform/experiments/m0/verify_engine_build.py`。
脚本从固定提交导出两个独立临时源码目录，用已有本机依赖离线编译，逐文件比较两次 dist 与正在使用的 dist 的 SHA-256（包括文件集合）。构建配置与锁文件须与固定提交一致；失败不写通过报告。成功报告位于 `.tmp/m0-tradingagents/build-reproduction.json`，记录 Node、锁文件摘要与产物清单。此验证不包含从空缓存重新安装依赖、跨平台编译或原生可执行文件打包。

```powershell
python -B experiments/m0/zhitu_history_capture.py
.venv-m0-qlib/Scripts/python.exe -B experiments/m0/verify_zhitu_history.py <capture_id>
```

第一条命令使用已有本地凭据，最多两次 GET。范围固定为平安银行 `000001.SZ` 的 2025-06-09 至 2025-06-18 日线，分别取不复权 `n` 和等比后复权 `br`，覆盖已知除息日。复用同一捕获 ID 只需执行第二条命令，全程离线。原始样本和快照在 `.tmp/zhitu-history/`，由 Git 忽略。实测 capture ID 见 PROGRESS。

第二条命令检查响应 SHA-256、日期对齐、原始 OHLC 和成交量单位。样本 `v` 按 100 股一手换算，因为 8 天的成交额除以换算后的股数均位于不复权当日高低价之间。两个口径的价格和供应商昨收分列，历史可得时间和复权锚点保留为未知。Parquet 和实际 Qlib 特征逐字段核对后发布 manifest，Qlib 原生精度为 float32。精确股数以 Parquet 为准。该快照仅用于研究数据核对，真实撮合待市场规则与覆盖验收。

## 版本化转换与实际回测（离线合成行情）

```powershell
.venv-m0-qlib/Scripts/python.exe -B experiments/m0/verify_qlib_pipeline.py
.venv-m0-qlib/Scripts/python.exe -B -m unittest discover -s experiments/m0 -p 'test_*.py' -v
```

4 个 `SYNTH_*` 虚构证券、48 个工作日 OHLCV（不是交易所日历），校验原始 CNY 价/股数/factor=1，保存 Parquet，通过 subprocess 只读复用仓库根 `references/qlib/scripts/dump_bin.py`。不联网、不读 Token、不修改 references。脚本依赖参考目录存在，正式部署前需独立封装/锁定来源。

实际 D API 核对 192 行六字段、证券与日历；按原生 float32 表示精确匹配，不假称原始 float64 无损。实际 TopkDropoutStrategy/SimulatorExecutor 跑两遍 45 会话/22 订单，上一会话收盘规则信号、下一会话开盘价成交，检查示例费用/整手/权益，按成交独立逐日重算现金和权益。订单完全一致、曲线容差 1e-8；不是模型预测或投资收益证据。

输出 `.tmp/m0-qlib-pipeline/snapshots/<version>/` 包含 bars.parquet、csv、provider、manifest；version 固定输入/转换器/config/pyqlib，manifest 记录各文件 SHA-256。读取前后校验；已有版本只核验，转换失败不发布。Windows 不依赖目录 rename，以独占目标目录、最后写入 manifest 为提交标记。中途失败可能留不可读目录，拒绝原地修复；不是正式并发发布服务。

`runs/<version>/` 保存 synthetic-report.csv、synthetic-orders.json、synthetic-positions.json 和 verification.json（含模式/限制/快照/适配器/锁文件/产物 hash）。重跑覆盖本版本实验报告，不覆盖快照。Qlib 的未来日历/common_infra/空切片等提醒保留，辅助指标缺值不作为已验收指标。

`--mode strict` 在引擎操作前拒绝。公司行动、PIT、历史成分/退市、停牌/封板/量限制、T+1、分板块规则/税费/滑点未验证。离线失败契约使用测试替身，真实引擎证据以独立脚本 exit 0 / verification 为准。实际记录见 PROGRESS。

## 环境预检（离线）

`python experiments/m0/probe_environment.py`

注意：此命令检查的是当前调用的 Python。量化包安装在独立环境，系统 Python 查不到这些包不表示项目环境未安装。

## 量化环境安装与运行

本轮环境为 Windows x64 / Python 3.12.10，目录 `.venv-m0-qlib/`（不入 Git）。采用 PyPI `pyqlib==0.9.7` 发布版 wheel，不修改或安装 references 中的源码，因此不宣称已验证参考仓库 HEAD。

安装输入为 `requirements-qlib.in`，解析后的精确版本保存在 `requirements-qlib-win-py312.lock.txt` 与备选 `requirements-qlib-win-py311.lock.txt`。两锁均含 `baostock==0.9.4`（估值/退市日子进程，D-049）。NumPy/Pandas 选择 1.x/2.x 兼容系列，MLflow/filelock 按参考基线已识别约束限制；后续升级须复验。

本机发布用的 Qlib 离线 wheelhouse（Git 忽略）刷新 baostock 时只下包本体，勿连带解析新版 pandas：

```powershell
.tmp/m1/Scripts/python.exe -m pip download baostock==0.9.4 --no-deps -d .tmp/m5a-wheelhouse/qlib
```

在 platform 目录运行：

```powershell
python -m venv .venv-m0-qlib
.venv-m0-qlib/Scripts/python.exe -m pip install --index-url https://pypi.org/simple -r experiments/m0/requirements-qlib-win-py312.lock.txt
.venv-m0-qlib/Scripts/python.exe -m pip check
.venv-m0-qlib/Scripts/python.exe experiments/m0/verify_qlib_environment.py
```

安装需要联网下载；验证脚本使用本地合成数据，实际调用 Qlib DatasetH/DataHandlerLP/LGBModel、LightGBM、pandas 及 scikit-learn，按日期隔离训练/验证/测试，预处理只在训练段拟合。产物写入 `.tmp/m0-qlib-smoke/`，含模型文本、合成预测、实验记录及 verification.json。该 smoke 不等于市场数据转换、真实回测、PIT 或参考仓库 HEAD 集成通过。

本轮 `pip check` 与训练/预测 smoke 均通过。未安装 CatBoost/XGBoost/PyTorch 的提示来自可选模型，不影响本次 LightGBM；MLflow 文件跟踪后端有弃用提醒，目前仅作固定版本下的本地实验记录，不作为正式平台存储方案。

## 智兔数据源验证（真实读取）

官方文档：https://www.zhituapi.com/hsstockapi.html

Token 配置在进程环境 `ZHITU_API_TOKEN`，或 Git 忽略的 `platform/.env.local` 中同名配置项。不要使用 `VITE_` 前缀，不把凭据放在命令参数中，也不要把含 Token 的 Postman 集合提交到仓库。

`python experiments/m0/zhitu_probe.py`

正常执行最多两次 GET：列表、000001 单股行情，无自动重试或重定向。支持 `--instruments-cache <本地原始列表JSON>` 复用已有列表，只请求一次行情。标准化前校验代码、交易所、价格、时间与数值类型，空值不转成零。所有凭据相关异常仅输出稳定错误码。业务 401/402/404/429 和 HTTP 错误分开记录。

成功后原始响应、标准化行情及 hash 清单保存至 Git 忽略的 `.tmp/zhitu/<抓取时间>/`。原始源时间和抓取时间分别记录；本地缓存列表的原抓取时间未单独留存，不将其视为本次新抓取的列表。时区按该沪深接口上下文解释为 Asia/Shanghai，并保留这一假设。

## 离线测试

`python -B -m unittest discover -s experiments/m0 -p test_zhitu_probe.py -v`

测试不使用真实 Token，也不访问网络；覆盖数据格式、成交量转换、错误响应、凭据回显拦截、重定向限制和完整实验的请求次数/路由/产物检查。实际接口连通记录见 `docs/PROGRESS.md`。
