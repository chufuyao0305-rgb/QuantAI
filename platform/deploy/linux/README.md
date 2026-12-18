# QuantAI Linux 部署准备

目标为 Linux x86_64，沿用 CPython 3.12.10 和 Node.js 22.20.0。使用 systemd 管理 API、Worker 和协调器，Nginx 提供同源 HTTPS。Windows 的 032 验收记录仅覆盖原发布包。

## 构建与安装

在独立 Linux 构建目录放入当前平台源码和 `references/qlib`，以及含固定引擎提交的 `references/TradingAgents` 仓库或 `references/TradingAgents.bundle`。可用同目录的 `Dockerfile.build` 创建构建环境。安装 Bash、Git、tar、Python（含 venv）和 Node 后，从构建目录根运行：

```bash
bash platform/deploy/linux/build.sh /absolute/path/to/quantai-release
python3.12 platform/backend/release_bundle.py verify /absolute/path/to/quantai-release
```

首次构建解析 Qlib 的 Linux 依赖，将冻结结果放入发布包并下载对应 wheel。复用该发布包及 wheelhouse 才能复用这次解析结果。构建机要使用与目标一致的架构和兼容的系统库。将发布目录传到目标机后，在其最终路径执行安装，避免移动已生成的虚拟环境。

```bash
release=/opt/quantai/releases/quantai-release
python3.12 "$release/platform/backend/release_bundle.py" verify "$release"
python3.12 "$release/platform/backend/release_bundle.py" install "$release"
```

## 目标机初始化

- 准备 PostgreSQL 专用空库，地址、库名和登录角色由目标环境决定，不在文档中写死。应用使用专用登录角色，并确保该库可用 `btree_gist`。从目标服务器验证登录与目标库身份后，再执行 `python -m alembic -c alembic.ini upgrade head`。在包内 `platform/backend` 目录使用包内 API 解释器执行，确认版本与包内 `alembic heads` 输出一致（当前代码 head 为 `048_dsl_strategy`，以发布包实际输出为准），再用 `bootstrap.py` 交互创建首位管理员。
- 准备 Redis 实例（地址与 DB 编号写入 `QUANTAI_BROKER_URL`）。从服务器验证认证和目标 DB 的占用情况，确保它可供 QuantAI 独占。Celery Worker 启动后会消费该库中的 `quantai-io`、`quantai-ai`、`quantai-compute` 队列。
- 创建系统用户 `quantai`，以 `/var/lib/quantai` 存放业务文件。将 `/opt/quantai/current` 指向已验证的发布目录，由 `root` 管理发布文件，`quantai` 需能读取代码并读写 artifact 目录。
- 创建权限为 `0600` 的 `/etc/quantai/quantai.env`，配置 `QUANTAI_DATABASE_URL`、`QUANTAI_BROKER_URL`、`QUANTAI_ORIGIN` 和 `QUANTAI_ARTIFACT_ROOT`。连接串中的密码按 URI 规则编码。首次验收保持外部模型开关关闭。
- 安装随包提供的 `quantai@.service` 到 `/etc/systemd/system/`。单元内的 `MemoryMax`、`CPUQuota` 等是未经 Linux 实测的占位值，部署后按角色用 `systemctl edit quantai@<角色>` 调整，尤其是 `worker-compute`（Qlib 训练与回测）。加载单元后启动 `quantai@api`、`quantai@worker-io`、`quantai@worker-ai`、`quantai@worker-compute` 和 `quantai@coordinator`。三类 Worker 分别消费 `quantai-io`、`quantai-ai`、`quantai-compute` 队列，互不阻塞。每月基准权重快照（GAP-21 Brinson）：安装 `quantai-benchmark-sync.service` 与 `quantai-benchmark-sync.timer` 后执行 `systemctl enable --now quantai-benchmark-sync.timer`。中证只公开最新月末权重，没有历史查询接口，因此快照必须按月累积；错过的月份无法回补，归因窗口只能从最早快照日起算。使用 `nginx.conf.example` 时，将主机名和证书路径替换为实际值，`QUANTAI_ORIGIN` 设为同一 HTTPS 源，测试配置后再加载 Nginx。

上线前从客户端验证受信任的 HTTPS、管理员登录、一个合成任务到终态和 SSE 重连。另在独立库与目录验证备份恢复，确认可按发布版本还原。
