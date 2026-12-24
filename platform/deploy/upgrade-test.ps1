<#
.SYNOPSIS
    QuantAI 测试环境一键升级与回滚脚本（本机构建 -> 上传 -> 远端加载与平滑重启）。

.DESCRIPTION
    默认采用本机 Docker 构建 linux/amd64 后端镜像并增量同步，避免远端服务器拉取公网镜像超时。
    不硬编码任何明文密码，直接复用本机 OpenSSH（建议先用 ssh-copy-id 或追加 ~/.ssh/id_ed25519.pub 配置免密）。

.EXAMPLE
    # 全量升级（前端 + 后端 + 数据库迁移）
    .\platform\deploy\upgrade-test.ps1

.EXAMPLE
    # 仅升级前端静态产物（约 15 秒，不重启后端）
    .\platform\deploy\upgrade-test.ps1 -Mode frontend

.EXAMPLE
    # 仅升级后端代码与迁移
    .\platform\deploy\upgrade-test.ps1 -Mode backend

.EXAMPLE
    # 仅同步 nginx.conf / docker-compose.yml 并平滑重载
    .\platform\deploy\upgrade-test.ps1 -Mode config

.EXAMPLE
    # 回滚到上一次升级前的版本（后端镜像 :prev 与前端 dist.prev）
    .\platform\deploy\upgrade-test.ps1 -Rollback
#>
[CmdletBinding()]
param(
    [ValidateSet('all', 'frontend', 'backend', 'config')]
    [string]$Mode = 'all',

    [string]$RemoteHost = '10.0.7.94',
    [int]$RemotePort = 22,
    [string]$RemoteUser = 'root',
    [string]$RemoteDir = '/opt/quantai-test',
    [string]$Origin = 'https://10.0.7.94:8443',
    [string]$ImageName = 'quantai-test-backend:latest',

    [switch]$SkipTypecheck,
    [switch]$SkipMigrate,
    [switch]$Rollback,
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$DeployDir = $PSScriptRoot
$PlatformDir = Split-Path -Parent $DeployDir
$FrontendDir = Join-Path $PlatformDir 'frontend'
$BackendDir = Join-Path $PlatformDir 'backend'
$TradingAgentsDir = Join-Path $PlatformDir '.tmp\m0-tradingagents\locked-14413379'
$RemoteTarget = "$RemoteUser@$RemoteHost"

function Write-Step([string]$Message) {
    Write-Host "`n==> $Message" -ForegroundColor Cyan
}

function Invoke-Checked([string]$Label, [scriptblock]$Action) {
    if ($DryRun) {
        Write-Host "[DryRun] $Label" -ForegroundColor Yellow
        return
    }
    # 原生命令（docker/tar/scp）会把进度写到 stderr；在 Stop 模式下会被误判为终止错误，
    # 因此此处放宽为 Continue，仅以退出码判定成败。
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $Action
    } finally {
        $ErrorActionPreference = $prevEap
    }
    if ($LASTEXITCODE -ne 0) {
        throw "$Label 失败（退出码 $LASTEXITCODE）"
    }
}

function Invoke-RemoteBash([string]$ScriptText, [string]$Label) {
    $lf = $ScriptText -replace "`r`n", "`n"
    if ($DryRun) {
        Write-Host "[DryRun] SSH $RemoteTarget ($Label):`n$lf" -ForegroundColor Yellow
        return
    }
    # 远端 docker compose 同样把进度写到 stderr，需放宽 ErrorActionPreference 避免被误判为终止错误
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $lf | & ssh -p $RemotePort $RemoteTarget "sed '1s/^\xef\xbb\xbf//' | tr -d '\r' | bash -s"
    } finally {
        $ErrorActionPreference = $prevEap
    }
    if ($LASTEXITCODE -ne 0) {
        throw "远端执行失败：$Label（退出码 $LASTEXITCODE）"
    }
}

function Upload-File([string]$LocalPath, [string]$RemotePath, [string]$Label) {
    Invoke-Checked $Label {
        & scp -P $RemotePort $LocalPath "${RemoteTarget}:${RemotePath}"
    }
}

function Test-RemoteSmoke([string]$BaseUrl) {
    if ($DryRun) {
        Write-Host "[DryRun] 跳过健康检查 ($BaseUrl)" -ForegroundColor Yellow
        return
    }
    Write-Step "执行部署后冒烟检查 ($BaseUrl)"

    $liveBody = (& curl.exe -skS --max-time 15 -w "`n%{http_code}" "$BaseUrl/api/v1/health/live") -join "`n"
    if ($LASTEXITCODE -ne 0) {
        throw "curl 访问 $BaseUrl/api/v1/health/live 失败"
    }
    $liveLines = $liveBody -split "`n"
    $liveCode = $liveLines[-1].Trim()
    $liveJson = ($liveLines[0..($liveLines.Length - 2)] -join "`n").Trim()
    if ($liveCode -ne '200' -or $liveJson -notmatch '"alive"\s*:\s*true') {
        throw "health/live 检查异常：HTTP $liveCode $liveJson"
    }
    Write-Host "[PASS] GET /api/v1/health/live -> 200 $liveJson" -ForegroundColor Green

    $homeBody = (& curl.exe -skS --max-time 15 -w "`n%{http_code}" "$BaseUrl/") -join "`n"
    if ($LASTEXITCODE -ne 0) {
        throw "curl 访问 $BaseUrl/ 失败"
    }
    $homeLines = $homeBody -split "`n"
    $homeCode = $homeLines[-1].Trim()
    $homeHtml = ($homeLines[0..($homeLines.Length - 2)] -join "`n")
    if ($homeCode -ne '200' -or $homeHtml -notmatch '<html') {
        throw "前端首页检查异常：HTTP $homeCode"
    }
    Write-Host "[PASS] GET / -> 200 HTML ($($homeHtml.Length) bytes)" -ForegroundColor Green
}

function Copy-CleanTree([string]$Source, [string]$Destination, [string[]]$ExcludeDirs) {
    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    $args = @($Source, $Destination, '/E', '/NFL', '/NDL', '/NJH', '/NJS', '/NC', '/NS', '/NP', '/XF', '*.pyc', '*.pyo')
    if ($ExcludeDirs.Count -gt 0) {
        $args += '/XD'
        $args += $ExcludeDirs
    }
    & robocopy @args | Out-Null
    # robocopy exit code 0..7 表示成功
    if ($LASTEXITCODE -gt 7) {
        throw "robocopy 复制失败（$Source -> $Destination，退出码 $LASTEXITCODE）"
    }
    $global:LASTEXITCODE = 0
}

# 1. 回滚模式
if ($Rollback) {
    Write-Step "回滚远端测试环境 (${RemoteTarget}:${RemoteDir}, Mode=$Mode)"
    $rollbackBackend = ($Mode -eq 'all' -or $Mode -eq 'backend').ToString().ToLower()
    $rollbackFrontend = ($Mode -eq 'all' -or $Mode -eq 'frontend').ToString().ToLower()
    $prevTag = $ImageName -replace ':[^:]+$', ':prev'

    $remoteRollback = @"
set -euo pipefail
cd "$RemoteDir"

if [ "$rollbackFrontend" = "true" ]; then
  if [ -d platform/frontend/dist.prev ]; then
    rm -rf platform/frontend/dist.rollback_tmp
    if [ -d platform/frontend/dist ]; then
      mv platform/frontend/dist platform/frontend/dist.rollback_tmp
    fi
    mv platform/frontend/dist.prev platform/frontend/dist
    rm -rf platform/frontend/dist.rollback_tmp
    docker compose up -d --force-recreate --no-deps quantai-web </dev/null
    echo "FRONTEND_ROLLED_BACK"
  else
    echo "WARN: 未找到 platform/frontend/dist.prev，跳过前端回滚"
  fi
fi

if [ "$rollbackBackend" = "true" ]; then
  if docker image inspect "$prevTag" >/dev/null 2>&1; then
    docker tag "$prevTag" "$ImageName"
    docker compose up -d --no-build </dev/null
    echo "BACKEND_ROLLED_BACK"
  else
    echo "ERROR: 未找到回滚镜像 $prevTag" >&2
    exit 1
  fi
fi

sleep 4
docker compose ps
"@
    Invoke-RemoteBash $remoteRollback "Rollback"
    Test-RemoteSmoke $Origin
    Write-Host "`n回滚完成（如含不兼容数据库迁移，请按需手动执行 alembic downgrade -1）。" -ForegroundColor Green
    exit 0
}

# 2. 正常升级模式
$StageDir = Join-Path $env:TEMP ("quantai-upgrade-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path $StageDir | Out-Null

try {
    $doFrontend = ($Mode -eq 'all' -or $Mode -eq 'frontend')
    $doBackend  = ($Mode -eq 'all' -or $Mode -eq 'backend')
    $doConfig   = ($Mode -eq 'all' -or $Mode -eq 'config')

    $distTarLocal = Join-Path $StageDir 'dist.tar.gz'
    $imgTarLocal  = Join-Path $StageDir 'quantai-test-backend.tar'
    $imgGzLocal   = Join-Path $StageDir 'quantai-test-backend.tar.gz'

    # 2.1 前端构建与打包
    if ($doFrontend) {
        Write-Step "构建前端静态产物"
        Push-Location $FrontendDir
        try {
            if (-not $SkipTypecheck) {
                Invoke-Checked "npm run typecheck" { & npm.cmd run typecheck }
            }
            Invoke-Checked "npm run build" { & npm.cmd run build }
        } finally {
            Pop-Location
        }
        Invoke-Checked "打包 frontend/dist" {
            & tar -czf $distTarLocal -C $FrontendDir dist
        }
    }

    # 2.2 后端镜像构建与导出
    if ($doBackend) {
        Write-Step "组装精简 Docker 构建上下文并构建 linux/amd64 镜像"
        $ctxDir = Join-Path $StageDir 'ctx'
        if (-not $DryRun) {
            Copy-CleanTree $BackendDir (Join-Path $ctxDir 'platform\backend') @('__pycache__', '.pytest_cache', '.mypy_cache')
            $vendorSource = Join-Path $PlatformDir 'vendor\tradingagents\locked-14413379'
            $engineSource = if (Test-Path $vendorSource) { $vendorSource } else { $TradingAgentsDir }
            if (Test-Path $engineSource) {
                $ctxEngineDir = Join-Path $ctxDir 'platform\vendor\tradingagents\locked-14413379'
                Copy-CleanTree $engineSource $ctxEngineDir @('node_modules', '.git')
                # 容器内无 git：预生成锁定提交的源码树清单，引擎据此逐文件校验 SHA-1
                $pinnedTree = Join-Path $ctxEngineDir 'pinned-source-tree.json'
                if (-not (Test-Path $pinnedTree)) {
                    $engineCommit = '1441337941cfca71085719daa1997cb3a4335694'
                    $referenceRepo = Join-Path (Split-Path -Parent $PlatformDir) 'references\TradingAgents'
                    $treeLines = @(& git -C $referenceRepo ls-tree -r $engineCommit src)
                    if ($LASTEXITCODE -ne 0 -or $treeLines.Count -eq 0) {
                        throw "无法从 $referenceRepo 生成 TradingAgents 锁定源码树清单"
                    }
                    $treeJson = [ordered]@{ commit = $engineCommit; tree = $treeLines } | ConvertTo-Json -Compress
                    [System.IO.File]::WriteAllText($pinnedTree, $treeJson, [System.Text.UTF8Encoding]::new($false))
                }
            } else {
                New-Item -ItemType Directory -Force -Path (Join-Path $ctxDir 'platform\vendor\tradingagents') | Out-Null
            }
            # Qlib 二进制导出脚本：按锁定提交只读导出，镜像内路径与 qlib_pipeline 期望一致
            $qlibCommit = '8a165037314818e6d6b93dc165841e5582063a74'
            $qlibRepo = Join-Path (Split-Path -Parent $PlatformDir) 'references\qlib'
            $dumpLines = & git -C $qlibRepo show "${qlibCommit}:scripts/dump_bin.py"
            if ($LASTEXITCODE -ne 0 -or -not $dumpLines) {
                throw "无法从 $qlibRepo 导出锁定提交的 scripts/dump_bin.py"
            }
            $ctxQlibScripts = Join-Path $ctxDir 'references\qlib\scripts'
            New-Item -ItemType Directory -Force -Path $ctxQlibScripts | Out-Null
            [System.IO.File]::WriteAllText((Join-Path $ctxQlibScripts 'dump_bin.py'), (($dumpLines -join "`n") + "`n"), [System.Text.UTF8Encoding]::new($false))
            New-Item -ItemType Directory -Force -Path (Join-Path $ctxDir 'deploy') | Out-Null
            Copy-Item (Join-Path $DeployDir 'Dockerfile') (Join-Path $ctxDir 'deploy\Dockerfile')
            # 确保 start-worker.sh 为 LF 行尾，避免 Linux 容器内报 /usr/bin/env: sh\r
            $swText = (Get-Content -Raw (Join-Path $DeployDir 'start-worker.sh')) -replace "`r`n", "`n"
            [System.IO.File]::WriteAllText((Join-Path $ctxDir 'deploy\start-worker.sh'), $swText, [System.Text.UTF8Encoding]::new($false))
        }

        Invoke-Checked "docker build ($ImageName)" {
            & docker build --platform linux/amd64 -t $ImageName -f (Join-Path $ctxDir 'deploy\Dockerfile') $ctxDir
        }
        Invoke-Checked "docker save ($ImageName)" {
            & docker save -o $imgTarLocal $ImageName
        }
        Write-Step "压缩后端镜像 tarball"
        if (-not $DryRun) {
            $fi = [System.IO.File]::OpenRead($imgTarLocal)
            try {
                $fo = [System.IO.File]::Create($imgGzLocal)
                try {
                    $gz = [System.IO.Compression.GZipStream]::new($fo, [System.IO.Compression.CompressionLevel]::Optimal)
                    try {
                        $fi.CopyTo($gz)
                    } finally {
                        $gz.Dispose()
                    }
                } finally {
                    $fo.Dispose()
                }
            } finally {
                $fi.Dispose()
            }
            Remove-Item $imgTarLocal -Force
            $mb = [Math]::Round((Get-Item $imgGzLocal).Length / 1MB, 2)
            Write-Host "镜像压缩完成：$imgGzLocal ($mb MB)" -ForegroundColor Gray
        }
    }

    # 2.3 上传变更产物到远端（绝不覆盖远端 .env 与 tls/）
    Write-Step "上传升级产物到 ${RemoteTarget}:${RemoteDir}"
    if ($doConfig) {
        Invoke-RemoteBash "mkdir -p `"$RemoteDir/deploy`"" "EnsureRemoteDeployDir"
        Upload-File (Join-Path $DeployDir 'nginx.conf') "$RemoteDir/deploy/nginx.conf" "上传 nginx.conf"
        Upload-File (Join-Path $DeployDir 'docker-compose.test.yml') "$RemoteDir/docker-compose.yml" "上传 docker-compose.yml"
    }
    if ($doFrontend) {
        Upload-File $distTarLocal "$RemoteDir/dist.tar.gz" "上传前端 dist.tar.gz"
    }
    if ($doBackend) {
        Upload-File $imgGzLocal "$RemoteDir/quantai-test-backend.tar.gz" "上传后端镜像 tar.gz"
    }

    # 2.4 远端原子切换、迁移与平滑重启
    Write-Step "在远端应用更新（含自动备份回滚点）"
    $prevTag = $ImageName -replace ':[^:]+$', ':prev'
    $runFe = $doFrontend.ToString().ToLower()
    $runBe = $doBackend.ToString().ToLower()
    $runCfg = $doConfig.ToString().ToLower()
    $runMig = ($doBackend -and (-not $SkipMigrate)).ToString().ToLower()

    $remoteApply = @"
set -euo pipefail
cd "$RemoteDir"

if [ "$runFe" = "true" ]; then
  echo "=== 应用前端更新（原子切换，保留 dist.prev） ==="
  mkdir -p platform/frontend
  rm -rf platform/frontend/dist.new
  mkdir -p platform/frontend/dist.new
  tar -xzf dist.tar.gz -C platform/frontend/dist.new --strip-components=1
  rm -rf platform/frontend/dist.prev
  if [ -d platform/frontend/dist ]; then
    mv platform/frontend/dist platform/frontend/dist.prev
  fi
  mv platform/frontend/dist.new platform/frontend/dist
  rm -f dist.tar.gz
  # bind-mount 按目录 inode 绑定；原子 mv 后必须重建 nginx 容器以挂载新 dist 的 inode
  docker compose up -d --force-recreate --no-deps quantai-web </dev/null
  echo "FRONTEND_UPDATED"
fi

if [ "$runBe" = "true" ]; then
  echo "=== 备份旧镜像为 $prevTag 并加载新镜像 ==="
  if docker image inspect "$ImageName" >/dev/null 2>&1; then
    docker tag "$ImageName" "$prevTag"
  fi
  docker load -i quantai-test-backend.tar.gz
  rm -f quantai-test-backend.tar.gz
fi

if [ "$runMig" = "true" ]; then
  echo "=== 执行 Alembic 数据库迁移 ==="
  docker compose run -T --rm --no-deps quantai-api alembic upgrade head </dev/null
  docker compose run -T --rm --no-deps quantai-api alembic current </dev/null
fi

if [ "$runBe" = "true" ] || [ "$runCfg" = "true" ]; then
  echo "=== 平滑重建并启动容器 ==="
  docker compose up -d --no-build </dev/null
  if [ "$runCfg" = "true" ]; then
    docker exec quantai-test-web nginx -t
    for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
      if docker exec quantai-test-web test -s /run/nginx.pid; then
        break
      fi
      sleep 0.5
    done
    docker exec quantai-test-web nginx -s reload
  fi
  sleep 5
fi

docker compose ps
"@
    Invoke-RemoteBash $remoteApply "ApplyUpgrade"

    # 2.5 部署后冒烟检查
    Test-RemoteSmoke $Origin
    Write-Host "`nQuantAI 测试环境升级完成（Mode=$Mode）。" -ForegroundColor Green
} finally {
    if (Test-Path $StageDir) {
        Remove-Item -Path $StageDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
