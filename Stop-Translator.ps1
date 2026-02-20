param(
  [switch]$Force,
  [int]$ApiPort = 3001,
  [switch]$NoRestart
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

function Stop-TranslatorBackendByCommand([string]$repoRoot) {
  $escapedRoot = [Regex]::Escape($repoRoot)
  try {
    $procs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
      Where-Object {
        ($_.Name -match '^(node|npm|npm\.cmd|powershell|pwsh)(\.exe)?$') -and
        ($_.CommandLine -match $escapedRoot) -and
        ($_.CommandLine -match '(server\\index\.js|npm\s+start|Start-Translator\.ps1)')
      }
  } catch {
    $procs = @()
  }

  foreach ($p in $procs) {
    try {
      Write-Info "Stopping API fallback process (PID $($p.ProcessId)) ..."
      if ($Force) { Stop-Process -Id $p.ProcessId -Force } else { Stop-Process -Id $p.ProcessId }
    } catch {
      Write-Warn "API: failed to stop fallback PID $($p.ProcessId)"
    }
  }
}

function Resolve-Git() {
  $gitCmd = (Get-Command 'git.exe' -ErrorAction SilentlyContinue | Select-Object -First 1).Source
  if (-not $gitCmd) {
    $gitCmd = (Get-Command 'git' -ErrorAction SilentlyContinue | Select-Object -First 1).Source
  }
  if (-not $gitCmd) {
    throw "'git' not found in PATH."
  }
  return $gitCmd
}

Kill-From-PidFile -name 'API' -pidFile (Join-Path $runDir 'api.pid')

# Fallback: kill listeners on the API port
Stop-ByPort -name 'API' -port $ApiPort
# Fallback: kill likely backend processes started from this repo
Stop-TranslatorBackendByCommand -repoRoot $root

Write-Info 'Stopped.'

$startScript = Join-Path $root 'Start-Translator.ps1'
if (-not (Test-Path $startScript)) {
  Write-Err "Start script not found: $startScript"
  throw "Cannot restart translator without Start-Translator.ps1"
}

try {
  $git = Resolve-Git
  Write-Info 'Force syncing with remote (overwrite local changes) ...'
  Push-Location $root
  try {
    $upstream = "origin/main"
    Write-Info "Sync target: $upstream"

    & $git fetch --all --prune
    if ($LASTEXITCODE -ne 0) { throw "git fetch failed with code $LASTEXITCODE" }

    $before = (& $git rev-parse --short HEAD).Trim()
    Write-Info "Before sync: $before"

    & $git reset --hard $upstream
    if ($LASTEXITCODE -ne 0) { throw "git reset --hard failed with code $LASTEXITCODE" }

    # Remove untracked + ignored files to fully mirror upstream tree
    & $git clean -fdx
    if ($LASTEXITCODE -ne 0) { throw "git clean failed with code $LASTEXITCODE" }

    # If repo uses submodules, force them to upstream commits too
    & $git submodule sync --recursive
    & $git submodule update --init --recursive --force
    if ($LASTEXITCODE -ne 0) { throw "git submodule update failed with code $LASTEXITCODE" }

    # If git-lfs exists, ensure large files are present
    $gitLfs = (& $git lfs version 2>$null)
    if ($LASTEXITCODE -eq 0) {
      & $git lfs pull
      if ($LASTEXITCODE -ne 0) { throw "git lfs pull failed with code $LASTEXITCODE" }
    }

    $after = (& $git rev-parse --short HEAD).Trim()
    if ($before -eq $after) {
      Write-Warn "Repo already matched upstream at $after (no tracked file changes to apply)."
    } else {
      Write-Info "After sync:  $after"
    }
  } finally {
    Pop-Location
  }
} catch {
  Write-Err "Unable to force-sync repo: $($_.Exception.Message)"
  throw
}

if ($NoRestart) {
  Write-Info 'NoRestart set. Pull/sync complete; skipping restart.'
  return
}

Write-Info 'Starting translator with rebuild...'
& $startScript -ApiPort $ApiPort -Rebuild
