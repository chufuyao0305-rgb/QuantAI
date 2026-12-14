# 版本与授权边界

2026-12-14 静态核对。这里记录源码和制品的权利声明、未解决事项及选型条件，不构成法律意见或上线批准。

## 本地参考仓库

版本列为 `git describe --tags --always`，带距离的值表示相对最近标签的提交位置。以完整 HEAD 固定源码。链接指向本地许可。索引来自 GitNexus list_repos，时间为 UTC，年份均为 2026，匹配表示 lastCommit 等于本地 HEAD。

| 仓库 / 分支 | Git 版本 | Commit | 许可范围 | 图谱 |
|---|---|---|---|---|
| tick-stock-panel / main | v0.5.0 | `11a52d3912b67654fbdebb857440b3522b3fc53d` | [工作台 MIT](../references/tick-stock-panel/LICENSE)，下见例外 | 匹配 12-13 02:46 |
| TradingAgents / main | v1.0.2-1-g1441337 | `1441337941cfca71085719daa1997cb3a4335694` | [Apache-2.0](../references/TradingAgents/LICENSE)，另有 licenses/ 下两份 OFL 字体许可 | 匹配 12-12 15:35 |
| qlib / main | v0.9.8-1-g8a165037 | `8a165037314818e6d6b93dc165841e5582063a74` | [MIT](../references/qlib/LICENSE) | 匹配 12-12 15:36 |
| TradingAgents-CN / main | v3.0.3-pro | `7f7afac61695d599edb7b579af004c236d940aa2` | [分层许可](../references/TradingAgents-CN/LICENSE)，tradingagents、cli、docs、tests、web 和根配置为 Apache-2.0。app、frontend、core 属专有组件，商业使用和分发须另核权利 | 匹配 12-12 15:36 |
| OpenBB / develop | ODP-53-g97d575ea360 | `97d575ea360144bafb71e986040f27f9df5d6cef` | [Apache-2.0](../references/OpenBB/LICENSE)，按该提交根声明 | 匹配 12-12 15:38 |
| akshare / main | v1.20.78 | `59d6666ce4c271f904b84667b2c8905f239b6e56` | [MIT](../references/akshare/LICENSE) | 未登记 |
| daily_stock_analysis / main | v3.36.0-14-g89c1c584 | `89c1c584c3cf06d37a2715cacfe222268346f418` | [MIT](../references/daily_stock_analysis/LICENSE) | 未登记 |

其余候选未发现独立本地仓库，包括 fuyao、TickFlow、Tushare、BaoStock、VectorBT、RD-Agent 和 Kronos。TSP 插件、SDK 版本与上游服务仓库分别记录。除 TSP 外本轮仅盘点声明，未核完传递依赖、模型、商标和数据集。

## TSP v0.5.0 分层核验

**宿主。** 根 LICENSE 与 [README 许可段](../references/tick-stock-panel/README.md#L305) 指向工作台 MIT。对适用代码可按 [MIT 条款](https://opensource.org/license/mit) 使用、修改及商业分发，副本或实质部分保留版权与许可声明。`CONTRIBUTING.md` 第 14 节涉及贡献再许可和未来变更，升级需重查标签。前端在 `frontend/src/components/OssLicenseDialog.tsx::TiveloLicenseNotice` 单独列出五个包及商用提示，核对清单时应与 `frontend/src/data/ossLicenses.ts` 一并查看。

**默认依赖。** [backend/pyproject.toml](../references/tick-stock-panel/backend/pyproject.toml#L7) 把以下五项列入基础依赖，backtest extra 为空。版本和来源取自 [backend/uv.lock](../references/tick-stock-panel/backend/uv.lock)。四个本地包沿用 TSP 提交和图谱，无独立仓库版本。

| 组件 | 锁定版本与来源 | 权利依据 |
|---|---|---|
| tivelo-contracts | 0.1.0a1，仓内 editable | [包声明](../references/tick-stock-panel/packages/tivelo-contracts/pyproject.toml) · [NOTICE](../references/tick-stock-panel/packages/tivelo-contracts/NOTICE) |
| tivelo-data | 0.1.0a1，仓内 editable | [包声明](../references/tick-stock-panel/packages/tivelo-data/pyproject.toml) · [NOTICE](../references/tick-stock-panel/packages/tivelo-data/NOTICE) |
| tivelo-market-cn | 0.1.0a1，仓内 editable | [包声明](../references/tick-stock-panel/packages/tivelo-market-cn/pyproject.toml) · [NOTICE](../references/tick-stock-panel/packages/tivelo-market-cn/NOTICE) |
| tivelo-extensions | 0.1.0a1，仓内 editable | [包声明](../references/tick-stock-panel/packages/tivelo-extensions/pyproject.toml) · [NOTICE](../references/tick-stock-panel/packages/tivelo-extensions/NOTICE) |
| tivelo-backtest | 0.1.0a5，PyPI 预发布 wheel | [发布页的许可、原生内核及制品证明](https://pypi.org/project/tivelo-backtest/0.1.0a5/) |

四个仓内包均声明 `PolyForm-Noncommercial-1.0.0 AND MIT`，各目录均含 LICENSE、LICENSE-MIT 和 NOTICE。Tivelo 有权许可的实现按非商业条款提供，既有 MIT 授权继续有效。不能在两项中自由选择，也不能把整个包所有历史代码都视为受限。要依赖历史 MIT 权利，需将实际复用文件、版本、来源及后续修改逐一对应。

**外部回测制品。** 发布者同样区分自有实现与源自 TSP 的 MIT 材料，说明使用私有仓库工作流及 Rust 原生内核。PyPI 的 CPython 3.11 Windows x64 发布证明对应提交 `b9b5b95dde89704e20c6cbbd2a11e25f93a0156e`。其 SHA-256 `9d5f70f0a3ba9a94f1ec759ef0f68b5e6f140fa296cbd21d3d000e42591689d9` 与锁文件第 1954 行一致。仅比对元数据，未下载或审查二进制。TSP 本地无该内核完整源码，也无其独立图谱。按外部受限依赖评估，源码交付与重建能力待确认。

**Pro。** [扩展发行说明](../references/tick-stock-panel/docs/engine-platform/extensions-and-releases.md) 要求匹配平台的签名包和本机商业凭证。`backend/app/backtest/strategy.py:1431–1446` 仅在 dynamic 分支打开回放，`dynamic_daily.py::open_dynamic_replay` 检查独立进程、版本至少 0.1.0a2、授权与原生入口。未见本地 Pro 实现或已授权版本，最低版本不能当作实际安装版本。普通 qfq/hfq 可避开该分支，五项基础依赖仍在。Pro 凭证可否覆盖基础包、客户部署或 SaaS 需书面确认。

## 使用场景与处置

- [PolyForm 原文](https://polyformproject.org/licenses/noncommercial/1.0.0.txt) 的 Noncommercial Purposes、Personal Uses、Noncommercial Organizations 按目的与主体界定范围。个人用途列举含无预期商业应用的条件。分发还需遵守 Notices。私有部署、内部研究、只提供网络服务或拆分进程均不足以证明符合许可。QuantAI 已预留商业化，不预设个人用途例外成立。
- 进入企业投研、收费服务或客户交付前，按实际主体、用途、版本、期限、部署设备、容器复制、修改、再分发、托管和升级范围核实书面权利。范围不清时暂停采用相关实现，转查历史来源或独立替换。
- [Lightweight Charts 许可证](../references/tick-stock-panel/frontend/public/third-party/lightweight-charts/LICENSE) 与 [NOTICE](../references/tick-stock-panel/frontend/public/third-party/lightweight-charts/NOTICE) 单列。发行前还要核对实际镜像中的 CLI、SDK、原生库和依赖清单。TickFlow 0.1.25、tdxaidata 1.2.2 见锁文件，数据合同另查展示、缓存、历史存储、模型训练、第三方模型传输、衍生结果和再分发权。此轮无供应商合同证据。

## 可追溯的历史备选

只读 `git show` 核对 TSP **v0.3.37**，提交 `f9cb383c5918c6a88a412f3ce43d59fe81b94ccc`，无专属索引。该标签根 LICENSE 为 MIT，`backend/app/backtest/engine.py:1964,2006` 有组合模拟方法，`backend/pyproject.toml` 和锁文件未检出 Tivelo，backend/app 下常规 Tivelo 导入匹配为零。尚未排除动态依赖和其他授权限制。

该版 `backend/app/services/backtest.py::_get_vbt` 延迟导入可选 VectorBT，锁定 0.28.2。[对应发布说明](https://pypi.org/project/vectorbt/0.28.2/) 列 Apache 2.0 附 Commons Clause，须按产品是否主要出售其功能等情况另核，不能按标准 Apache-2.0 放行。仅 backend/app 与 frontend/src 两目录，`git diff --shortstat v0.3.37 v0.5.0 -- backend/app frontend/src` 已涉及 427 个文件。这个数字说明版本偏移，不能折算为补丁工时。
