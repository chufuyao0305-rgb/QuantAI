param([switch]$ApiOnly, [string]$BrowserPattern, [switch]$SyntheticOnly)
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true
$env:POSTGRES_PASSWORD = [guid]::NewGuid().ToString("N")
$env:QUANTAI_TEST_PASSWORD = [guid]::NewGuid().ToString("N")
$env:QUANTAI_ORIGIN = "https://127.0.0.1:5191"
Push-Location $PSScriptRoot
$env:QUANTAI_ARTIFACT_ROOT = Join-Path (Resolve-Path ../.tmp) ("m1-check-" + [guid]::NewGuid().ToString("N"))
$python = (Resolve-Path ../.tmp/m1/Scripts/python.exe).Path
try {
    $redis = docker run --rm -d -p 127.0.0.1::6379 redis:7-alpine
    $redisPort = (docker port $redis 6379/tcp).Split(':')[-1]
    $env:QUANTAI_BROKER_URL = "redis://127.0.0.1:$redisPort/0"
    $id = docker run --rm -d -e POSTGRES_PASSWORD -e POSTGRES_DB=qa_test -p 127.0.0.1::5432 postgres:16
    $port = (docker port $id 5432/tcp).Split(':')[-1]
    $env:QUANTAI_DATABASE_URL = "postgresql+psycopg://postgres:$($env:POSTGRES_PASSWORD)@127.0.0.1:$port/qa_test"
    for ($n=0; $n -lt 60; $n++) {
        Start-Sleep -Milliseconds 500
        if ((docker logs $id 2>&1 | Out-String) -match 'PostgreSQL init process complete') { break }
    }
    & $python -m alembic upgrade head
    & $python -m alembic downgrade base
    & $python -m alembic upgrade head
    $testOptions = @()
    if ($SyntheticOnly) {
        # Do not consume a local personal capture or opt into a live probe.
        $testOptions = @('-k', 'not test_personal_sample and not test_live_online_probe')
    }
    & $python -m pytest -q --tb=short -p no:cacheprovider test_identity.py test_tasks.py test_snapshots.py test_reference.py test_watchlists.py test_backup.py test_daily_offline.py test_recovery_report.py test_retention.py test_capacity.py test_capacity_report.py @testOptions
    & $python check_capacity.py
    & $python check_queue_capacity.py
    . ./dev-https.ps1
    & $python check_https_capacity.py
    # Workers are idle here: take a consistent test-only recovery checkpoint.
    & $python check_restore.py prepare
    & $python operations.py --dependencies-only
    $bundle = $env:QUANTAI_ARTIFACT_ROOT + '-backup'
    & $python backup.py create $bundle --container $id --database qa_test --artifacts $env:QUANTAI_ARTIFACT_ROOT --writers-stopped
    & $python backup.py verify $bundle
    $env:QUANTAI_RESTORE_STARTED_AT = [DateTimeOffset]::UtcNow.ToString('o')
    $restoreWatch = [System.Diagnostics.Stopwatch]::StartNew()
    docker cp (Join-Path $bundle 'database.dump') ($id + ':/tmp/quantai-check.dump')
    docker exec $id createdb -U postgres qa_restore
    docker exec $id pg_restore -U postgres -d qa_restore --exit-on-error /tmp/quantai-check.dump
    $restoreWatch.Stop()
    $env:QUANTAI_RESTORE_SECONDS = $restoreWatch.Elapsed.TotalSeconds.ToString([System.Globalization.CultureInfo]::InvariantCulture)
    $env:QUANTAI_RESTORE_ARTIFACT_ROOT = Join-Path $bundle 'artifacts'
    & $python check_restore.py
    $probe = & $python check_broker.py prepare
    docker pause $redis
    try {
        $offline = Start-Process -WindowStyle Hidden -FilePath $python -ArgumentList "check_broker.py offline $probe" -PassThru
        if (!$offline.WaitForExit(30000)) {
            $offline.Kill($true)
            throw "Redis outage probe timed out"
        }
        if ($offline.ExitCode -ne 0) { throw "Unexpected outbox state during Redis outage" }
    } finally {
        docker unpause $redis
    }
    & $python check_broker.py online $probe
    if (!$ApiOnly) {
        & $python test_identity.py
        & $python check_process_health.py reset
        $worker = Start-Process -WindowStyle Hidden -FilePath $python -ArgumentList '-m celery -A worker:queue worker --pool=solo --concurrency=1 --without-gossip --without-mingle' -PassThru
        $coordinator = Start-Process -WindowStyle Hidden -FilePath $python -ArgumentList 'worker.py' -PassThru
        & $python check_process_health.py ready
        . ./dev-https.ps1
        Set-Location ..
        Remove-Item Env:POSTGRES_PASSWORD
        if ($BrowserPattern) {
            & ./node_modules/.bin/playwright.cmd test --config=playwright.identity.ts --grep $BrowserPattern
        } else {
            & ./node_modules/.bin/playwright.cmd test --config=playwright.identity.ts
        }
        foreach ($child in @($worker,$coordinator)) {
            if ($child -and !$child.HasExited) { $child.Kill($true); $child.WaitForExit() }
        }
        Set-Location $PSScriptRoot
        & $python check_process_health.py stopped
    }
} finally {
    foreach ($child in @($worker,$coordinator)) {
        if ($child -and !$child.HasExited) { $child.Kill($true); $child.WaitForExit() }
    }
    if ($redis) { docker stop -t 2 $redis }
    if ($id) { docker stop -t 2 $id }
    Pop-Location
}




