$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
$env:POSTGRES_PASSWORD=[guid]::NewGuid().ToString('N')
$env:QUANTAI_TEST_PASSWORD=[guid]::NewGuid().ToString('N')
$env:QUANTAI_ORIGIN='https://127.0.0.1:5191'
$env:QUANTAI_ARTIFACT_ROOT=Join-Path (Split-Path $PSScriptRoot) '.tmp'
Push-Location $PSScriptRoot
try {
    $redis=docker run --rm -d -p 127.0.0.1::6379 redis:7-alpine
    $redisPort=(docker port $redis 6379/tcp).Split(':')[-1]
    $env:QUANTAI_BROKER_URL="redis://127.0.0.1:$redisPort/0"
    $postgres=docker run --rm -d -e POSTGRES_PASSWORD -e POSTGRES_DB=qa_test -p 127.0.0.1::5432 postgres:16
    $env:QA_TEST_CONTAINER=$postgres
    $pgPort=(docker port $postgres 5432/tcp).Split(':')[-1]
    $env:QUANTAI_DATABASE_URL="postgresql+psycopg://postgres:$($env:POSTGRES_PASSWORD)@127.0.0.1:$pgPort/qa_test"
    for ($n=0;$n -lt 60;$n++) { Start-Sleep -Milliseconds 500; $logs = & { $ErrorActionPreference='Continue'; docker logs $postgres 2>&1 | Out-String }; if ($logs -match 'PostgreSQL init process complete') { break } }
    & ../.tmp/m1/Scripts/python.exe check_maintenance.py
} finally {
    if ($redis) { docker stop -t 2 $redis }
    if ($postgres) { docker stop -t 2 $postgres }
    Pop-Location
}
