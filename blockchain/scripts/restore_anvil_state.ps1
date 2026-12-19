<#
.SYNOPSIS
    Restore primary_state.json from a SHA-256 verified backup directory under backups/anvil_state_backups/.
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$BackupDir
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BlockchainDir = Split-Path -Parent $ScriptDir
$StateDir = Join-Path $BlockchainDir "anvil_state"
$StateFile = Join-Path $StateDir "primary_state.json"
$MarkerFile = Join-Path $StateDir ".initialized"

$BackupState = Join-Path $BackupDir "primary_state.json"
$BackupManifest = Join-Path $BackupDir "state_backup.sha256.json"

if (-not (Test-Path $BackupState) -or -not (Test-Path $BackupManifest)) {
    Write-Error "Invalid backup directory: missing primary_state.json or state_backup.sha256.json"
    exit 1
}

$manifest = Get-Content -Raw $BackupManifest | ConvertFrom-Json
$actualSha = (Get-FileHash -Algorithm SHA256 -Path $BackupState).Hash.ToLower()
if ($actualSha -ne $manifest.sha256.ToLower()) {
    Write-Error "SHA-256 verification failed for backup! Expected=$($manifest.sha256) Actual=$actualSha"
    exit 2
}

$null = Get-Content -Raw $BackupState | ConvertFrom-Json

# Refuse restore while 8545 is active
$client = $null
try {
    $client = [System.Net.Sockets.TcpClient]::new()
    $client.Connect("127.0.0.1", 8545)
    $client.Close()
    Write-Error "Port 8545 is currently running. Stop Anvil first via stop_anvil_primary.ps1 before restoring."
    exit 3
} catch {
    if ($client) { $client.Dispose() }
}

New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
Copy-Item -Path $BackupState -Destination $StateFile -Force
@{
    restored_from = $BackupDir
    restored_utc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    sha256 = $actualSha
} | ConvertTo-Json | Set-Content -Path $MarkerFile -Encoding UTF8

Write-Output "ANVIL_STATE_RESTORED state=$StateFile sha256=$actualSha"
