<#
.SYNOPSIS
    Safely start the persistent primary AURA TRACE Foundry Anvil RPC node (127.0.0.1:8545).
.DESCRIPTION
    Enforces fail-closed state checks: if the node was previously initialized (.initialized marker exists)
    and primary_state.json is missing, empty, or invalid JSON, startup refuses to boot an empty replacement
    chain. Pass -Bootstrap ONLY during explicit initial deployment creation.
#>
param(
    [switch]$Bootstrap,
    [switch]$Foreground
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BlockchainDir = Split-Path -Parent $ScriptDir
$StateDir = Join-Path $BlockchainDir "anvil_state"
$StateFile = Join-Path $StateDir "primary_state.json"
$MarkerFile = Join-Path $StateDir ".initialized"
$PidFile = Join-Path $StateDir "anvil_8545.pid"
$LogFile = Join-Path $StateDir "anvil_8545.log"
$AnvilExe = Join-Path $env:USERPROFILE ".foundry\bin\anvil.exe"

if (-not (Test-Path $AnvilExe)) {
    Write-Error "Foundry anvil.exe not found at $AnvilExe. Install official Foundry first."
    exit 1
}

New-Item -ItemType Directory -Force -Path $StateDir | Out-Null

# Refuse to run if port 8545 already has an active listener
$existingConn = $null
try {
    $existingConn = [System.Net.Sockets.TcpClient]::new()
    $existingConn.Connect("127.0.0.1", 8545)
    $existingConn.Close()
    Write-Error "Port 127.0.0.1:8545 is already active. Stop the running node before restarting."
    exit 2
} catch {
    if ($existingConn) { $existingConn.Dispose() }
}

$MarkerExists = Test-Path $MarkerFile
$StateExists = Test-Path $StateFile

$StateRel = "anvil_state/primary_state.json"

if ($MarkerExists) {
    if (-not $StateExists) {
        Write-Error "FAIL-CLOSED: Established Anvil state file missing ($StateFile). Restore from backup instead of booting an empty chain."
        exit 3
    }
    $item = Get-Item $StateFile
    if ($item.Length -lt 64) {
        Write-Error "FAIL-CLOSED: Established Anvil state file is unexpectedly empty or truncated ($($item.Length) bytes)."
        exit 4
    }
    try {
        $null = Get-Content -Raw $StateFile | ConvertFrom-Json
    } catch {
        Write-Error "FAIL-CLOSED: Anvil state file is corrupted/unreadable JSON: $_"
        exit 5
    }
    $AnvilArgs = @(
        "--host", "127.0.0.1",
        "--port", "8545",
        "--chain-id", "31337",
        "--load-state", $StateRel,
        "--dump-state", $StateRel,
        "--state-interval", "5",
        "--preserve-historical-states"
    )
} else {
    if (-not $Bootstrap) {
        Write-Error "FAIL-CLOSED: No initialized primary Anvil state marker found ($MarkerFile). Pass -Bootstrap explicitly to create a fresh chain."
        exit 6
    }
    if ($StateExists) {
        Write-Error "FAIL-CLOSED: $StateFile exists without $MarkerFile; verify or remove manually before -Bootstrap."
        exit 7
    }
    $AnvilArgs = @(
        "--host", "127.0.0.1",
        "--port", "8545",
        "--chain-id", "31337",
        "--state", $StateRel,
        "--state-interval", "5",
        "--preserve-historical-states"
    )
}

if ($Foreground) {
    Push-Location $BlockchainDir
    try {
        Write-Output "Starting persistent Anvil RPC on 127.0.0.1:8545 (chainId=31337)..."
        & $AnvilExe @AnvilArgs
        exit $LASTEXITCODE
    } finally {
        Pop-Location
    }
}

$proc = Start-Process -FilePath $AnvilExe -WorkingDirectory $BlockchainDir -ArgumentList $AnvilArgs -RedirectStandardOutput $LogFile -RedirectStandardError ($LogFile + ".err") -PassThru -WindowStyle Hidden
Set-Content -Path $PidFile -Value $proc.Id -Encoding ASCII

# Wait up to 15s for RPC readiness
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        $body = '{"jsonrpc":"2.0","method":"eth_chainId","params":[],"id":1}'
        $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8545" -Method Post -ContentType "application/json" -Body $body -TimeoutSec 2
        if ($resp.result -eq "0x7a69") {
            $ready = $true
            break
        }
    } catch { }
}

if (-not $ready) {
    Write-Error "Anvil failed to become ready on 127.0.0.1:8545."
    exit 8
}

if (-not $MarkerExists) {
    # Persist initial genesis snapshot and write initialization marker
    try {
        $null = Invoke-RestMethod -Uri "http://127.0.0.1:8545" -Method Post -ContentType "application/json" -Body '{"jsonrpc":"2.0","method":"anvil_dumpState","params":[],"id":2}' -TimeoutSec 5
        Start-Sleep -Seconds 6
    } catch { }
    @{
        initialized_utc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
        chain_id = 31337
        state_file = "primary_state.json"
    } | ConvertTo-Json | Set-Content -Path $MarkerFile -Encoding UTF8
}

Write-Output "ANVIL_STARTED pid=$($proc.Id) rpc=http://127.0.0.1:8545 chainId=31337 state=$StateFile"
