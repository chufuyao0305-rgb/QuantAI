param([string]$Release,[switch]$Browser,[switch]$Capacity,[switch]$Faults,[int]$WebPort=5191,[int]$ApiPort=8191)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
$sourcePython=(Resolve-Path (Join-Path $PSScriptRoot '../.tmp/m1/Scripts/python.exe')).Path
$app=Split-Path $PSScriptRoot
if ($Release) { $app=Join-Path (Resolve-Path -LiteralPath $Release).Path 'platform' }
$python=Join-Path $app '.tmp/m1/Scripts/python.exe'
$run=Join-Path $app 'run.ps1'
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Install the release before running acceptance.' }
$initialState=& $run status | ConvertFrom-Json
if ($initialState.status -in @('starting','running','stopping')) { throw 'Stop the existing managed runtime before running acceptance.' }
$env:POSTGRES_PASSWORD=[guid]::NewGuid().ToString('N')
$env:QUANTAI_TEST_PASSWORD=[guid]::NewGuid().ToString('N')
$env:QUANTAI_ORIGIN="https://127.0.0.1:$WebPort"
$env:QUANTAI_ARTIFACT_ROOT=Join-Path (Split-Path $PSScriptRoot) ('.tmp/m5a-check-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $env:QUANTAI_ARTIFACT_ROOT | Out-Null
Push-Location $PSScriptRoot
try {
    $redis=docker run --rm -d -p 127.0.0.1::6379 redis:7-alpine
    $redisPort=(docker port $redis 6379/tcp).Split(':')[-1]
    $env:QUANTAI_BROKER_URL="redis://127.0.0.1:$redisPort/0"
    $postgres=docker run --rm -d -e POSTGRES_PASSWORD -e POSTGRES_DB=qa_test -p 127.0.0.1::5432 postgres:16
    $pgPort=(docker port $postgres 5432/tcp).Split(':')[-1]
    $env:QUANTAI_DATABASE_URL="postgresql+psycopg://postgres:$($env:POSTGRES_PASSWORD)@127.0.0.1:$pgPort/qa_test"
    for ($n=0;$n -lt 60;$n++) {
        Start-Sleep -Milliseconds 500
        if ((docker logs $postgres 2>&1 | Out-String) -match 'PostgreSQL init process complete') { break }
    }
    Push-Location (Join-Path $app 'backend')
    try { & $python -m alembic upgrade head } finally { Pop-Location }
    & $run doctor
    & $run start -ApiPort $ApiPort
    & $sourcePython (Join-Path $PSScriptRoot 'check_runtime.py')
    & $run diagnose
    if ($Browser) {
        try {
            & $sourcePython (Join-Path $PSScriptRoot 'test_identity.py')
            $env:QUANTAI_RELEASE_URL=$env:QUANTAI_ORIGIN
            Push-Location (Join-Path (Split-Path $PSScriptRoot) 'frontend')
            try { & ./node_modules/.bin/playwright.cmd test --config=playwright.identity.ts }
            finally { Pop-Location;Remove-Item Env:QUANTAI_RELEASE_URL -ErrorAction SilentlyContinue }
        } catch {
            $browserFailure=$_
            Write-Warning 'Browser acceptance failed. Continuing the independent runtime checks.'
        }
    }
    & $run stop
    & $run start -ApiPort $ApiPort
    & $sourcePython (Join-Path $PSScriptRoot 'check_runtime.py')
    if ($Capacity) {
        try { & $sourcePython (Join-Path $PSScriptRoot 'check_release_capacity.py') }
        catch {
            $capacityFailure=$_
            Write-Warning 'Capacity acceptance failed. Continuing the independent runtime checks.'
        }
    }
    & $run stop
    if ($Faults) {
        Push-Location (Join-Path $app 'backend')
        try {
            . ./dev-https.ps1
            & $python -c 'import runpy,sys; sys.argv=sys.argv[1:]; runpy.run_path(sys.argv[0], run_name="__main__")' (Join-Path $PSScriptRoot 'check_runtime_faults.py') $ApiPort
        } finally {
            Remove-Item Env:QA_DEV_KEY,Env:QA_DEV_CERT -ErrorAction SilentlyContinue
            Pop-Location
        }
    }
    if ($browserFailure) { throw $browserFailure }
    if ($capacityFailure) { throw $capacityFailure }
} finally {
    try { & $run stop } catch { Write-Warning 'Managed stop failed; inspect runtime state.' }
    if ($redis) { docker stop -t 2 $redis }
    if ($postgres) { docker stop -t 2 $postgres }
    Pop-Location
}
