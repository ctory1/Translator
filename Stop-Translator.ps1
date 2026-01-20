param(
  [switch]$Force,
  [int]$ApiPort = 3001
)

$ErrorActionPreference = 'Stop'

function Write-Info($m) { Write-Host $m -ForegroundColor Cyan }
function Write-Warn($m) { Write-Host $m -ForegroundColor Yellow }
function Write-Err($m)  { Write-Host $m -ForegroundColor Red }

$root = $PSScriptRoot
if (-not $root) { $root = Split-Path -Parent $MyInvocation.MyCommand.Path }
$runDir = Join-Path $root '.run'

function Kill-From-PidFile($name, $pidFile) {
  if (-not (Test-Path $pidFile)) { Write-Warn "${name}: no pid file (${pidFile})"; return }
  $procId = Get-Content $pidFile | Select-Object -First 1
  if (-not $procId) { Write-Warn "${name}: empty pid file"; return }
  try {
    $proc = Get-Process -Id $procId -ErrorAction Stop
    Write-Info "Stopping ${name} (PID ${procId}) ..."
    if ($Force) { Stop-Process -Id $procId -Force } else { Stop-Process -Id $procId }
    Start-Sleep -Milliseconds 300
  } catch {
    Write-Warn "${name}: process ${procId} not found or already stopped"
  }
  Remove-Item -Force -ErrorAction SilentlyContinue $pidFile
}

function Stop-ByPort([string]$name, [int]$port) {
  try {
    $procs = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique
  } catch { $procs = @() }
  if (-not $procs) {
    Write-Warn "${name}: no listener on port ${port}"
    return
  }
  foreach ($processId in $procs) {
    try {
      Write-Info "Stopping ${name} by port ${port} (PID ${processId}) ..."
      if ($Force) { Stop-Process -Id $processId -Force } else { Stop-Process -Id $processId }
    } catch {
      Write-Warn "${name}: failed to stop PID ${processId}"
    }
  }
}

Kill-From-PidFile -name 'API' -pidFile (Join-Path $runDir 'api.pid')

# Fallback: kill listeners on the API port
Stop-ByPort -name 'API' -port $ApiPort

Write-Info 'Done.'
