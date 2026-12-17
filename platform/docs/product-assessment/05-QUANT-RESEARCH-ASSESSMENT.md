# 05 — 量化研究中心深度评估

> **分析阶段**：阶段 4（只读源码深度审计）
> **核心审计对象**：`datasets.py`、`trainings.py`、`prediction_backtests.py`、`engines/feature_contract.py`、`engines/train_local.py`、`engines/train_process.py`、`engines/predict_backtest_local.py`、`engines/qlib_local.py`、`engines/training_guard_checks.py`、`experiments/m0/verify_qlib_model_backtest.py`

---

## 一、核心定性结论

**结论：量化研究中心呈现出极端的“工程防泄漏严谨度高（L4 级工程纪律）× 金融研究可用性极低（仅跑在合成随机游走上的 4 因子单模型原型，真实市场能力 L0）”反差。**

- **是否真实集成了 Qlib？** **是**。在独立 `.venv-m0-qlib` 子进程中真实调用了 `pyqlib 0.9.7` 的 `DatasetH`、`DataHandlerLP`、`LGBModel`、`qlib.workflow.R`、`SignalWCache`、`qlib.backtest` 以及只读 `references/qlib/scripts/dump_bin.py`（`engines/train_local.py:42-76`、`engines/predict_backtest_local.py:59-67`）。
- **是否具备真实市场量化研究能力？** **否**。整个量化研究管道被硬编码锁死在 `datasets.py:14-39` 的 `synthetic_multi` 随机游走数据（3—20 只虚构标的 `SYNTH_0..N`、20—120 个工作日）与 `engines/feature_contract.py` 的 4 个固定价量特征上，**与真实 A 股市场数据 0% 接通**。

---

## 二、Qlib 实际调用链拆解

```mermaid
flowchart LR
    DS["datasets.py\n(synthetic_multi: 3..20股, 20..120日, seed)"]
    TR["trainings.py\n(segments / rolling 分段校验 + 入队)"]
    WK["worker.py -> train_process.py\n(拉起 .venv-m0-qlib 子进程, 租约续期/取消)"]
    TL["train_local.py\nmake_fixture() 生成随机 OHLCV\n-> dump_bin.py 转 Qlib bin\n-> build_inputs() 算 4 特征"]
    SP["split_rows() + validate_selected()\n时间隔离 + 跨界标签 purge\nStandardScaler 仅 fit train"]
    QL["Qlib DatasetH + DataHandlerLP\n+ LGBModel.fit() / predict()\n+ R.start() MLflow Recorder"]
    RP["双跑复现校验 (attempts=1,2)\n输出 model.txt + preprocessing.json\n+ predictions.parquet + evaluation.parquet"]
    RG["trainings.result() 写入 PG\nmodels / predictions 表 (SHA-256)"]
    PB["prediction_backtests.py\n-> predict_backtest_local.py\nQlib SignalWCache + TopkDropout"]

    DS --> TR --> WK --> TL --> SP --> QL --> RP --> RG --> PB
```

**值得保留的工程亮点**：
1. **严格防前视与防数据泄漏护栏**：`train_local.py:29-38, 50` 强制 `StandardScaler` 仅拟合训练集、禁止跨分段标签（`validate_selected` 校验）、支持多窗口滚动验证（`trainings.py:81-95`），且配备了 `training_guard_checks.py` 专项泄漏注入回归测试。
2. **强可重复性与血缘追踪**：训练产物双跑复现（`rtol=1e-8`）、记录依赖锁哈希/适配器哈希/Python 版本/因子版本/数据种子与模型种子，读取模型与预测时重算 SHA-256 防篡改（`trainings.py:200-234`、`prediction_backtests.py:60-78`）。

---

## 三、量化研究 24 项能力逐项核查

| 能力项 | 成熟度 | 源码实现现状与证据 | 缺失能力与差距 |
| --- | --- | --- | --- |
| **量化研究项目 / 实验管理** | L2 | `trainings` 表记录单次训练任务与参数；底层虽调用 `qlib.workflow.R.start()`，但 MLflow 仅落临时运行目录随即销毁，未搭建持久实验对比/跟踪面板 | 无项目/实验分组管理、无跨实验指标排行榜、无超参对比视图 |
| **研究股票池 / 数据集管理 / 快照** | L2（真实市场 L0） | `datasets.py` 仅允许 `kind='synthetic_multi'`（随机生成 `SYNTH_0..N`），持久化 `input_hash` 与 `factor_spec` | **无法绑定真实 A 股全市场、指数成分股（沪深300/中证500）或 PIT 数据集** |
| **特征工程 / 因子库 / 因子表达式 / 自定义因子** | **L1** | `engines/feature_contract.py` 硬编码 **4 个极简公式**（`return_1`、`return_3`、`intraday`、`range`）；`/quant/factors` 页面仅只读展示这 4 行 JSON | 无 Qlib Alpha158 / Alpha360 因子库、无自定义表达式解析器（如 Qlib 表达式引擎）、无基本面/估值/技术面/筹码/资金流因子、无因子计算与入库引擎 |
| **因子有效性检验**（IC / Rank IC / ICIR / 分层收益 / 衰减 / 相关性 / 中性化） | **L0** | 全代码库无任何因子 IC、Rank IC、ICIR、分组分层回测、因子相关性矩阵、因子半衰期衰减、行业/市值中性化或去极值/横截面标准化实现 | **量化研究核心空白**：平台无法回答“一个因子在 A 股是否有效” |
| **多因子组合与多因子评分** | **L0** | 无多因子加权、ICIR 加权、回归/ML 合成打分与横截面排名模块 | 仅有单模型 LightGBM 输出的合成打分 |
| **机器学习模型管理与训练** | L3（仅合成单模型） | `trainings.py` + `train_local.py` 支持 LightGBM 回归训练，支持配置 `num_boost_round`、`early_stopping_rounds`、`learning_rate`、`num_leaves`、`min_data_in_leaf`、`seed`；固定单线程确定性运行 | 仅支持 LightGBM 回归单算法，无线性/岭回归、XGBoost、CatBoost、神经网络（MLP/GRU/Transformer）、无分类/排序目标（LambdaRank）、无网格/贝叶斯调参 |
| **训练/验证/测试集划分** | L4（静态） | 支持显式分段 `[train, valid, test]` 与滚动窗口 `rolling(window_size, step, num_windows)`，严格顺序不重叠 + 跨界标签清除（`trainings.py:30-95`） | `rolling` 比例写死 `50%/20%/30%`，不支持自定义切分比例或按真实日期切分 |
| **模型评估** | **L1—L2** | `train_local.py:133` 虽将 `realized_return` 与 `score` 写入临时 `evaluation.parquet`，但 `trainings.result()`（`164-173`）**仅落库成交笔数与行数，完全未计算和展示模型预测质量指标** | 缺少测试集 IC / Rank IC / ICIR / MSE / MAE / R² / Top-Bottom 多空收益 / 特征重要性 / 残差分布等核心模型评估指标 |
| **模型版本管理 / 预测 / 信号生成** | L3（仅合成） | `models` 与 `predictions` 表支持不可变版本登记、SHA-256 防篡改校验，产出 `predictions.parquet`（含 `available_at`）供 Qlib `TopkDropout` 策略消费 | 仅覆盖虚构标的 `SYNTH_*`；预测对象全部序列化为大 JSON 塞入 PostgreSQL `task_results.payload`（`trainings.py:148-183`），真实全市场规模（5000 股 × 多年）会瞬间撑爆数据库 JSONB 字段 |
| **研究结果可重复性** | L4（静态） | 锁定依赖哈希、适配器哈希、Python 可执行文件哈希、随机种子，双跑容差 `1e-8` 核验 | 依赖运行期导入 `experiments/m0/`，且 `versioned_runs.py:23-28` 硬编码 Windows `.venv-m0-qlib/Lib/site-packages` 与 `Scripts/python.exe` 路径（Linux 环境必失败！） |

---

## 四、阶段 4（量化侧）发现的工程与架构问题

1. **【P0】量化研究与真实 A 股完全断链**：`datasets.py` 不支持从 `pit_datasets` 或真实行情仓库构建数据集，导致整个量化研究模块在真实投资研究中完全不可用。
2. **【P1】跨平台硬编码路径 Bug（`versioned_runs.py:23, 27`）**：`environment()` 写死 `.venv-m0-qlib/Lib/site-packages` 与 `.venv-m0-qlib/Scripts/python.exe`，在 Linux 部署环境下直接抛 `FileNotFoundError` / `REPRODUCTION_ENVIRONMENT_UNAVAILABLE`，阻断所有版本化回测与复现！
3. **【P1】模型评估指标缺失与产物存储不可扩展**：训练完成不输出 IC/Rank IC/R²/特征重要性；将完整 `predictions` 与 `model_text` 内联存入 PostgreSQL `task_results` JSONB 而非外部对象/Parquet 文件，不具备真实全市场扩展能力。
4. **【P1】因子研究层几乎空白**：缺少因子库、自定义表达式与因子检验（IC/分层/中性化），无法支撑专业量化研究人员的日常工作流。
