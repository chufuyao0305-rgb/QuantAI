<#
.SYNOPSIS
    QuantAI 测试站每日运维健康与长稳观测巡检脚本（零密码，复用 OpenSSH 免密）。

.DESCRIPTION
    用于连续 20+ 交易日无人值守长稳观测，汇总容器健康度、HTTPS 端点存活、磁盘水位、
    Alembic 迁移版本以及 7 项核心定时调度（湖同步/资讯/信号推送/盘中监控/周度复盘等）的最近运行结果。

.EXAMPLE
    .\platform\deploy\health-check-test.ps1

.EXAMPLE
    .\platform\deploy\health-check-test.ps1 -OutLog .\platform\.tmp\health-history.jsonl
#>
[CmdletBinding()]
param(
    [string]$RemoteHost = '10.0.7.94',
    [string]$RemoteUser = 'root',
    [string]$RemoteDir = '/opt/quantai-test',
    [string]$Origin = 'https://quantai.test.xygpark.com',
    [int]$DiskWarnPct = 85,
    [string]$OutLog = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Target = "$RemoteUser@$RemoteHost"
$NowIso = (Get-Date).ToString('yyyy-MM-ddTHH:mm:ssK')

# 1. HTTPS 外部存活检查（容忍自签证书）
$HealthStatus = 0
try {
    $code = & curl.exe -sk -o NUL -w "%{http_code}" --max-time 8 "$Origin/api/v1/health/live"
    $HealthStatus = [int]$code
} catch {
    $HealthStatus = 0
}

# 2. 远端容器 + 磁盘 + 调度与业务表只读巡检
$RemotePy = @'
import json, os
from datetime import datetime, timezone
from sqlalchemy import create_engine, text

eng = create_engine(os.environ["QUANTAI_DATABASE_URL"])
out = {"checked_at_utc": datetime.now(timezone.utc).isoformat(), "schedules": [], "digests_total": 0, "intraday_today": 0}
with eng.connect() as conn:
    for r in conn.execute(text(
        "SELECT kind, enabled, last_run_at, last_outcome FROM login_summary_schedules ORDER BY kind"
    )).fetchall():
        out["schedules"].append({
            "kind": r[0],
            "enabled": bool(r[1]),
            "last_run_at": r[2].isoformat() if r[2] else None,
            "last_outcome": r[3],
        })
    out["digests_total"] = int(conn.execute(text("SELECT count(*) FROM daily_signal_digests")).scalar() or 0)
    out["intraday_today"] = int(conn.execute(text(
        "SELECT count(*) FROM intraday_alert_logs WHERE trade_date = CURRENT_DATE"
    )).scalar() or 0)
print(json.dumps(out, ensure_ascii=False))
'@

$Containers = (& ssh -o BatchMode=yes -o ConnectTimeout=8 $Target "cd $RemoteDir && docker compose ps --format '{{.Name}}|{{.Status}}'") -join "`n"
$DiskLine = (& ssh -o BatchMode=yes -o ConnectTimeout=8 $Target "df -P /opt | tail -1")
$AlembicHead = (& ssh -o BatchMode=yes -o ConnectTimeout=8 $Target "docker exec quantai-test-api alembic current 2>&1") -join " "
$DbJson = $RemotePy | & ssh -o BatchMode=yes -o ConnectTimeout=8 $Target "docker exec -i quantai-test-api python -"
$DbData = $DbJson | ConvertFrom-Json

$DiskPct = 0
if ($DiskLine -match '(\d+)%') { $DiskPct = [int]$Matches[1] }

$Summary = [ordered]@{
    timestamp      = $NowIso
    origin         = $Origin
    health_http    = $HealthStatus
    disk_pct       = $DiskPct
    disk_ok        = ($DiskPct -lt $DiskWarnPct)
    alembic        = $AlembicHead.Trim()
    containers     = @($Containers -split "`n" | Where-Object { $_.Trim() -ne '' })
    digests_total  = $DbData.digests_total
    intraday_today = $DbData.intraday_today
    schedules      = $DbData.schedules
}

Write-Host "=== QuantAI 测试站健康巡检 ($NowIso) ===" -ForegroundColor Cyan
Write-Host ("HTTPS /health/live : {0}" -f $HealthStatus) -ForegroundColor $(if ($HealthStatus -eq 200) { 'Green' } else { 'Red' })
Write-Host ("磁盘占用 (/opt)    : {0}% (阈值 < {1}%)" -f $DiskPct, $DiskWarnPct) -ForegroundColor $(if ($DiskPct -lt $DiskWarnPct) { 'Green' } else { 'Yellow' })
Write-Host ("Alembic 迁移版本   : {0}" -f $Summary.alembic)
Write-Host "容器状态:"
foreach ($c in $Summary.containers) { Write-Host "  - $c" }
Write-Host ("信号日报总数: {0} | 今日盘中异动: {1}" -f $Summary.digests_total, $Summary.intraday_today)
Write-Host "定时调度状态:"
foreach ($s in $Summary.schedules) {
    $run = if ($s.last_run_at) { $s.last_run_at } else { '未触发' }
    $out = if ($s.last_outcome) { $s.last_outcome } else { '-' }
    Write-Host ("  - {0,-20} enabled={1,-5} last={2,-32} outcome={3}" -f $s.kind, $s.enabled, $run, $out)
}

if ($OutLog -ne '') {
    $dir = Split-Path -Parent $OutLog
    if ($dir -and -not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    ($Summary | ConvertTo-Json -Depth 6 -Compress) | Add-Content -Path $OutLog -Encoding UTF8
    Write-Host "已追加巡检记录至: $OutLog" -ForegroundColor DarkGray
}
