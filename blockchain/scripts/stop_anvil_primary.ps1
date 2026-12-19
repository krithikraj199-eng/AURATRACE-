<#
.SYNOPSIS
    Gracefully flush and stop the primary AURA TRACE Foundry Anvil RPC node (127.0.0.1:8545).
#>
$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BlockchainDir = Split-Path -Parent $ScriptDir
$StateDir = Join-Path $BlockchainDir "anvil_state"
$StateFile = Join-Path $StateDir "primary_state.json"
$PidFile = Join-Path $StateDir "anvil_8545.pid"

# 1. Flush current in-memory state + historical states to disk via RPC before shutdown
try {
    $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8545" -Method Post -ContentType "application/json" -Body '{"jsonrpc":"2.0","method":"anvil_dumpState","params":[],"id":99}' -TimeoutSec 5
    if (-not $resp.result) {
        Write-Warning "anvil_dumpState returned empty result."
    }
    Start-Sleep -Seconds 6  # allow --state-interval 5 periodic persistence flush too
} catch {
    Write-Warning "Could not invoke anvil_dumpState via 127.0.0.1:8545: $_"
}

# 2. Stop Anvil process cleanly
$stopped = $false
if (Test-Path $PidFile) {
    $pidVal = (Get-Content -Raw $PidFile).Trim()
    if ($pidVal -match '^\d+$') {
        $p = Get-Process -Id ([int]$pidVal) -ErrorAction SilentlyContinue
        if ($p -and $p.ProcessName -match 'anvil') {
            Stop-Process -Id $p.Id -ErrorAction SilentlyContinue
            Start-Sleep -Seconds 2
            $stopped = $true
        }
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

if (-not $stopped) {
    Get-Process -Name "anvil" -ErrorAction SilentlyContinue | ForEach-Object {
        Stop-Process -Id $_.Id -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 2
}

if (-not (Test-Path $StateFile) -or ((Get-Item $StateFile).Length -lt 64)) {
    Write-Error "Anvil state file is missing or unexpectedly small after stop ($StateFile)."
    exit 2
}

$hash = (Get-FileHash -Algorithm SHA256 -Path $StateFile).Hash.ToLower()
Write-Output "ANVIL_STOPPED_CLEANLY state=$StateFile bytes=$((Get-Item $StateFile).Length) sha256=$hash"
