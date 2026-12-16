param(
    [ValidateSet('start','stop','status','doctor','diagnose','retention-preview','plan','upgrade','restore')][string]$Command='status',
    [string]$Config,
    [int]$ApiPort=8191,
    [string]$Release,
    [string]$Artifacts,
    [string]$Backup,
    [string]$Container,
    [string]$PlanSha256,
    [string]$SourceBinding,
    [string]$NewDatabase
)
$ErrorActionPreference='Stop'
if ($Config) { . (Resolve-Path -LiteralPath $Config).Path }
$python=Join-Path $PSScriptRoot '.tmp/m1/Scripts/python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Install the locked release environment first.' }
if ($Command -eq 'doctor') {
    $release=Join-Path (Split-Path $PSScriptRoot) 'release.json'
    if (Test-Path -LiteralPath $release) { & $python (Join-Path $PSScriptRoot 'backend/release_doctor.py') --release (Split-Path $PSScriptRoot) }
    else { & $python (Join-Path $PSScriptRoot 'backend/release_doctor.py') }
} elseif ($Command -in @('diagnose','retention-preview')) {
    $arguments=@($Command)
    if ($Backup) { $arguments+=@('--backup-root',$Backup) }
    & $python (Join-Path $PSScriptRoot 'backend/release_diagnostics.py') @arguments
} elseif ($Command -in @('plan','upgrade','restore')) {
    if (!$Release -or !$Artifacts) { throw 'Explicit Release and Artifacts arguments required.' }
    $arguments=@($Command,'--release',$Release,'--artifacts',$Artifacts)
    if ($Backup) { $arguments+=@('--backup',$Backup) }
    if ($Container) { $arguments+=@('--container',$Container) }
    if ($PlanSha256) { $arguments+=@('--plan-sha256',$PlanSha256) }
    if ($SourceBinding) { $arguments+=@('--source-binding',$SourceBinding) }
    if ($NewDatabase) { $arguments+=@('--new-database',$NewDatabase) }
    & $python (Join-Path $PSScriptRoot 'backend/maintenance.py') @arguments
} else {
    if ($Command -eq 'start') { . (Join-Path $PSScriptRoot 'backend/dev-https.ps1') }
    try { & $python (Join-Path $PSScriptRoot 'backend/runtime.py') $Command --api-port $ApiPort }
    finally { if ($Command -eq 'start') { Remove-Item Env:QA_DEV_KEY,Env:QA_DEV_CERT -ErrorAction SilentlyContinue } }
}
exit $LASTEXITCODE
