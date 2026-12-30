param([switch]$ApiOnly, [string]$BrowserPattern, [switch]$SyntheticOnly, [switch]$Capacity, [switch]$BrowserOnly)
$ErrorActionPreference = "Stop"
if ($BrowserOnly -and ($ApiOnly -or $Capacity)) { throw "BrowserOnly cannot be combined with ApiOnly or Capacity" }
$PSNativeCommandUseErrorActionPreference = $true
$env:POSTGRES_PASSWORD = [guid]::NewGuid().ToString("N")
$env:QUANTAI_TEST_PASSWORD = [guid]::NewGuid().ToString("N")
$env:QUANTAI_ORIGIN = "https://127.0.0.1:5191"
Push-Location $PSScriptRoot
$env:QUANTAI_ARTIFACT_ROOT = Join-Path (Resolve-Path ../.tmp) ("m1-check-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $env:QUANTAI_ARTIFACT_ROOT | Out-Null
$python = (Resolve-Path ../.tmp/m1/Scripts/python.exe).Path
try {
    # Every model call in the suites goes to the loopback DeepSeek test double, never the provider.
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start(); $doublePort = $listener.LocalEndpoint.Port; $listener.Stop()
    $modelDouble = Start-Process -WindowStyle Hidden -FilePath $python -ArgumentList "deepseek_test_double.py $doublePort" -PassThru
    $env:QUANTAI_DEEPSEEK_BASE_URL = "http://127.0.0.1:$doublePort"
    $env:DEEPSEEK_API_KEY = "test-double-key"
    $env:QUANTAI_TRADINGAGENTS_LIVE_ENABLED = "1"
    $env:QUANTAI_LIVE_MODELS_ENABLED = "1"
    $redis = docker run --rm -d -p 127.0.0.1::6379 redis:7-alpine
    $redisPort = (docker port $redis 6379/tcp).Split(':')[-1]
    $env:QUANTAI_BROKER_URL = "redis://127.0.0.1:$redisPort/0"
    $id = docker run --rm -d --label quantai.backup-rehearsal=isolated --label quantai.application-backup=enabled -e POSTGRES_PASSWORD -e POSTGRES_DB=qa_test -p 127.0.0.1::5432 postgres:16
    $env:QUANTAI_BACKUP_REHEARSAL_CONTAINER = $id
    $env:QUANTAI_APPLICATION_BACKUP_CONTAINER = $id
    $env:QUANTAI_APPLICATION_BACKUP_ROOT = $env:QUANTAI_ARTIFACT_ROOT + "-application-backups"
    $env:QUANTAI_APPLICATION_BACKUP_OPERATOR = "browser-m2"
    $port = (docker port $id 5432/tcp).Split(':')[-1]
    $env:QUANTAI_DATABASE_URL = "postgresql+psycopg://postgres:$($env:POSTGRES_PASSWORD)@127.0.0.1:$port/qa_test"
    for ($n=0; $n -lt 60; $n++) {
        Start-Sleep -Milliseconds 500
        $logs = & { $ErrorActionPreference = "Continue"; docker logs $id 2>&1 | Out-String }
        if ($logs -match 'PostgreSQL init process complete') { break }
    }
    & $python -m alembic upgrade head
    & $python -m alembic downgrade base
    & $python -m alembic upgrade head
    if (!$BrowserOnly) {
    $testOptions = @()
    & $python -m pytest -q --tb=short -p no:cacheprovider test_model_management.py
    if ($LASTEXITCODE -ne 0) { throw "test_model_management.py failed with exit code $LASTEXITCODE" }
    if ($SyntheticOnly) {
        # Do not consume a local personal capture or opt into a live probe.
        $testOptions = @('-k', 'not test_personal_sample and not test_live_online_probe')
    }
    & $python -m pytest -q --tb=short -p no:cacheprovider test_identity.py test_engine_adapter.py test_workflow_versions.py test_workflow_admission.py test_models.py test_research_admission.py test_research_evidence.py test_backtests.py test_baseline_accounting.py test_qlib_boundary.py test_screens.py test_factor_eval.py test_trainings.py test_m3b.py test_joint_screens.py test_pit_quant_loop.py test_paper.py test_portfolios.py test_news_alerts.py test_stage5_fusion_webhooks.py test_public_news.py test_news_intelligence.py test_news_intelligence_db.py test_tasks.py test_worker_routing.py test_reference_cache.py test_portfolio_optimize.py test_portfolio_attribution.py test_official_constituents.py test_alert_schedules.py test_snapshots.py test_reference.py test_instrument_catalog.py test_watchlists.py test_market_data.py test_stock_research.py test_pit_data.py test_pit_backtest.py test_pit_lake_and_screens.py test_screening_p0.py test_screening_p2.py test_lake_research.py test_market_overview_and_live_workflow.py test_stage7_events_stream_unified_bt.py test_qlib_alpha158_and_decoupling.py test_tradingagents_multi_agent.py test_stage6_dsl_portfolio_risk.py test_gap12_ai_strategy_loop.py test_gap13_strategy_deployments.py test_strategy_center_alignment.py test_daily_signals.py test_gap17_hallucination_guard.py test_user_preferences.py test_open_api_mcp.py test_gap23_compliance_and_artifacts.py test_zhitu_fundamentals.py test_zhitu_realtime.py test_backup.py test_backup_status.py test_daily_offline.py test_recovery_report.py test_retention.py test_release.py test_capacity.py test_capacity_report.py test_quant_phase4.py test_quant_phase5.py test_quant_phase6.py test_quant_workspace.py test_quant_phase3.py test_joint_lake_research.py test_stage_g_quant_and_fundamentals.py test_stage_h_combo_and_pit_factors.py @testOptions
    if ($LASTEXITCODE -ne 0) { throw "backend pytest suite failed with exit code $LASTEXITCODE" }
    # Capacity measurements are an explicit stage-end check, not a development default.
    if ($Capacity) {
        & $python check_capacity.py
        & $python check_queue_capacity.py
        . ./dev-https.ps1
        & $python check_https_capacity.py
        & $python check_http_capacity.py
        & $python check_sse_latency.py
    }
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
            $offline.Kill()
            throw "Redis outage probe timed out"
        }
        if ($offline.ExitCode -ne 0) { throw "Unexpected outbox state during Redis outage" }
    } finally {
        docker unpause $redis
    }
    & $python check_broker.py online $probe
    }
    if (!$ApiOnly) {
        $env:QUANTAI_PIT_LAKE_ROOT = $env:QUANTAI_ARTIFACT_ROOT + "-lake"
        & $python test_identity.py
        & $python check_process_health.py reset
        $worker = Start-Process -WindowStyle Hidden -FilePath $python -ArgumentList '-m celery -A worker:queue worker -Q quantai,quantai-io,quantai-ai,quantai-compute --pool=solo --concurrency=1 --without-gossip --without-mingle' -PassThru
        $coordinator = Start-Process -WindowStyle Hidden -FilePath $python -ArgumentList 'worker.py' -PassThru
        & $python check_process_health.py ready
        . ./dev-https.ps1
        Set-Location ../frontend
        Remove-Item Env:POSTGRES_PASSWORD
        if ($BrowserPattern) {
            & ./node_modules/.bin/playwright.cmd test --config=playwright.identity.ts --grep $BrowserPattern
        } else {
            & ./node_modules/.bin/playwright.cmd test --config=playwright.identity.ts
        }
        $playwrightExit = $LASTEXITCODE
        foreach ($child in @($worker,$coordinator)) {
            if ($child -and !$child.HasExited) { $child.Kill(); $child.WaitForExit() }
        }
        Set-Location $PSScriptRoot
        & $python check_process_health.py stopped
        if ($playwrightExit -ne 0) { throw "playwright browser suite failed with exit code $playwrightExit" }
    }
} finally {
    foreach ($child in @($worker,$coordinator,$modelDouble)) {
        if ($child -and !$child.HasExited) { $child.Kill(); $child.WaitForExit() }
    }
    if ($redis) { docker stop -t 2 $redis }
    if ($id) { docker stop -t 2 $id }
    Pop-Location
}


