# Dot-source in each backend terminal before starting API or Worker.
$config = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'connections.local') | ConvertFrom-Json
foreach ($entry in $config.PSObject.Properties) {
    [Environment]::SetEnvironmentVariable($entry.Name, [string]$entry.Value, 'Process')
}
Remove-Variable config
