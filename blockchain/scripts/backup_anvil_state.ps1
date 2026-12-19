<#
.SYNOPSIS
    Create a timestamped, SHA-256 verified backup of the primary Anvil state inside gitignored backups/.
#>
$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BlockchainDir = Split-Path -Parent $ScriptDir
$RootDir = Split-Path -Parent $BlockchainDir
$StateFile = Join-Path $BlockchainDir "anvil_state\primary_state.json"

if (-not (Test-Path $StateFile)) {
    Write-Error "Cannot backup missing state file: $StateFile"
    exit 1
}

# Flush latest state if Anvil RPC is live
try {
    $null = Invoke-RestMethod -Uri "http://127.0.0.1:8545" -Method Post -ContentType "application/json" -Body '{"jsonrpc":"2.0","method":"anvil_dumpState","params":[],"id":51}' -TimeoutSec 3
    Start-Sleep -Seconds 6
} catch { }

$stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$BackupDir = Join-Path $RootDir "backups\anvil_state_backups\$stamp"
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

$DestFile = Join-Path $BackupDir "primary_state.json"
Copy-Item -Path $StateFile -Destination $DestFile -Force

$sha = (Get-FileHash -Algorithm SHA256 -Path $DestFile).Hash.ToLower()
$meta = @{
    created_utc = $stamp
    bytes = (Get-Item $DestFile).Length
    sha256 = $sha
}
$meta | ConvertTo-Json | Set-Content -Path (Join-Path $BackupDir "state_backup.sha256.json") -Encoding UTF8

# Also copy deployment.json if present (metadata only, zero private keys)
$depJson = Join-Path $RootDir "app\contracts\deployment.json"
if (Test-Path $depJson) {
    Copy-Item -Path $depJson -Destination (Join-Path $BackupDir "deployment.json") -Force
}

Write-Output "ANVIL_BACKUP_CREATED dir=$BackupDir bytes=$($meta.bytes) sha256=$sha"
