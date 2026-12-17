# Dot-source in each backend terminal before starting API or Worker.
$config = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'connections.local') | ConvertFrom-Json
foreach ($entry in $config.PSObject.Properties) {
    [Environment]::SetEnvironmentVariable($entry.Name, [string]$entry.Value, 'Process')
}
Remove-Variable config
$envLocal = Join-Path (Split-Path $PSScriptRoot -Parent) '.env.local'
if (Test-Path -LiteralPath $envLocal) {
    foreach ($line in [IO.File]::ReadAllLines($envLocal)) {
        $name, $value = $line -split '=', 2
        if ($name -eq 'ZHITU_API_TOKEN' -and $value) {
            [Environment]::SetEnvironmentVariable($name, $value.Trim().Trim('"').Trim("'"), 'Process')
        }
    }
}
Remove-Variable envLocal
$deepseek = Join-Path $PSScriptRoot 'deepseek.env.local'
if (Test-Path -LiteralPath $deepseek) {
    foreach ($line in [IO.File]::ReadAllLines($deepseek)) {
        $name, $value = $line -split '=', 2
        if ($name -match '^(DEEPSEEK_API_KEY|QUANTAI_LIVE_MODELS_ENABLED|QUANTAI_TRADINGAGENTS_LIVE_ENABLED)$') {
            [Environment]::SetEnvironmentVariable($name, $value.Trim(), 'Process')
        }
    }
}
Remove-Variable deepseek
