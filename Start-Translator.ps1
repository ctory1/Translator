param(
  [int]$ApiPort = 3001,
  [string]$ApiHost = '0.0.0.0',   # 0.0.0.0 for LAN access; 127.0.0.1 for local only
  [string]$PublicHost = '' ,       # e.g., '10.100.2.107' for messages
  [switch]$Rebuild                 # force rebuild of frontend even if dist exists
)

$ErrorActionPreference = 'Stop'

function Write-Info($m) { Write-Host $m -ForegroundColor Cyan }
function Write-Warn($m) { Write-Host $m -ForegroundColor Yellow }
function Write-Err($m)  { Write-Host $m -ForegroundColor Red }

# Resolve repo root from this script location
$root = $PSScriptRoot
if (-not $root) { $root = Split-Path -Parent $MyInvocation.MyCommand.Path }
$serverDir = Join-Path $root 'server'
$appDir    = Join-Path $root 'app'
$runDir    = Join-Path $root '.run'
New-Item -ItemType Directory -Force -Path $runDir | Out-Null

# Resolve npm executable robustly on Windows (npm.cmd)
function Resolve-Npm() {
  $npmCmd = (Get-Command 'npm.cmd' -ErrorAction SilentlyContinue | Select-Object -First 1).Source
  if (-not $npmCmd) {
    $npmCmd = (Get-Command 'npm' -ErrorAction SilentlyContinue | Select-Object -First 1).Source
  }
  if (-not $npmCmd) {
    throw "'npm' not found in PATH. Install Node.js/npm and try again."
  }
  return $npmCmd
}
$NpmPath = Resolve-Npm

function Invoke-NpmChecked([string[]]$NpmArgs, [string]$WorkingDir) {
  Push-Location $WorkingDir
  try {
    & $NpmPath @NpmArgs
    if ($LASTEXITCODE -ne 0) {
      throw "npm $($NpmArgs -join ' ') failed with exit code $LASTEXITCODE in $WorkingDir"
    }
  } finally {
    Pop-Location
  }
}

function Install-NodeDeps([string]$Dir) {
  $lockFile = Join-Path $Dir 'package-lock.json'
  if (Test-Path $lockFile) {
    Write-Info "Installing dependencies with npm ci in $Dir ..."
    Invoke-NpmChecked -NpmArgs @('ci') -WorkingDir $Dir
  } else {
    Write-Warn "No package-lock.json in $Dir. Using npm install instead of npm ci."
    Invoke-NpmChecked -NpmArgs @('install') -WorkingDir $Dir
  }
}

# Resolve Python launcher/binary: prefer 'python', else 'py' on Windows
function Resolve-Python() {
  $cmd = (Get-Command 'python' -ErrorAction SilentlyContinue | Select-Object -First 1)
  if ($cmd -and $cmd.Source) { return $cmd.Source }
  $cmd = (Get-Command 'py' -ErrorAction SilentlyContinue | Select-Object -First 1)
  if ($cmd -and $cmd.Source) { return $cmd.Source }
  return 'python'
}

function Test-Port([int]$p) {
  try {
    $client = New-Object System.Net.Sockets.TcpClient
    $async  = $client.BeginConnect('127.0.0.1', $p, $null, $null)
    $ok     = $async.AsyncWaitHandle.WaitOne(150)
    if ($ok) { $client.EndConnect($async) }
    $client.Close()
    return $ok
  } catch { return $false }
}

function Wait-For-Port([int]$p, [int]$timeoutSec = 30) {
  $deadline = (Get-Date).AddSeconds($timeoutSec)
  while ((Get-Date) -lt $deadline) {
    if (Test-Port $p) { return $true }
    Start-Sleep -Milliseconds 200
  }
  return $false
}

# Compute API base for the frontend build/previews
if (-not $PublicHost -or $PublicHost.Trim() -eq '') {
  # Try to auto-detect a non-loopback IPv4 for convenience; fall back to localhost
  try {
    $ip = (Get-NetIPAddress -AddressFamily IPv4 -PrefixOrigin Manual -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike '127.*' } | Select-Object -First 1 -ExpandProperty IPAddress)
    if (-not $ip) { $ip = '127.0.0.1' }
    $PublicHost = $ip
  } catch { $PublicHost = '127.0.0.1' }
}
$ApiBase = "http://${PublicHost}:${ApiPort}"

## Frontend: build first so the server can serve app/dist on the same port
if ($Rebuild -or -not (Test-Path (Join-Path $appDir 'dist'))) {
  Write-Info "Building frontend with API base $ApiBase ..."
  # Single-port mode: use same-origin API
  $env:VITE_API_BASE = ""
  if (-not (Test-Path (Join-Path $appDir 'node_modules'))) { Install-NodeDeps -Dir $appDir }
  Invoke-NpmChecked -NpmArgs @('run', 'build') -WorkingDir $appDir
}

Write-Info "Starting Translator API on ${ApiHost}:${ApiPort} ..."

# Start backend API (server/index.js via npm start)
$backendEnv = @{
  'PORT' = "$ApiPort";
  'HOST' = $ApiHost;
}
if (-not (Test-Path (Join-Path $serverDir 'node_modules'))) {
  Install-NodeDeps -Dir $serverDir
}
# Windows PowerShell 5.1 does not support -Environment; set env vars for this process before launching
$oldPort = $env:PORT; $oldHost = $env:HOST; $oldPy = $env:PYTHON_BIN; $oldProv = $env:TRANSLATE_PROVIDER
$pyBin = Resolve-Python
# Quick validation that Python is executable
try {
  & $pyBin -c "import sys; print(sys.version)" | Out-Null
} catch {
  Write-Err "Python executable not working: $pyBin"
  Write-Err "Ensure Python is installed and in PATH for this PowerShell session."
  throw
}
$env:PORT = "$ApiPort"; $env:HOST = $ApiHost; $env:PYTHON_BIN = $pyBin; $env:TRANSLATE_PROVIDER = "googletrans"
$backend = Start-Process -FilePath $NpmPath -ArgumentList 'start' -WorkingDirectory $serverDir -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runDir 'api.out.log') -RedirectStandardError (Join-Path $runDir 'api.err.log')
# Restore previous env in the parent process
$env:PORT = $oldPort; $env:HOST = $oldHost; $env:PYTHON_BIN = $oldPy; $env:TRANSLATE_PROVIDER = $oldProv
Set-Content -Path (Join-Path $runDir 'api.pid') -Value $backend.Id

if (Wait-For-Port -p $ApiPort -timeoutSec 30) {
  Write-Info "API ready: $ApiBase/health"
  Write-Info "UI available at: http://${PublicHost}:${ApiPort}/"
} else {
  Write-Warn "API did not bind to port $ApiPort within timeout. Check logs in .run/api.err.log"
}

# Open Windows Firewall for API port (idempotent-ish)
try {
  $ruleName = "Translator API ${ApiPort}"
  $existing = (netsh advfirewall firewall show rule name="$ruleName" | Select-String -Pattern "Rule Name:" -ErrorAction SilentlyContinue)
  if (-not $existing) {
    netsh advfirewall firewall add rule name="$ruleName" dir=in action=allow protocol=TCP localport=$ApiPort | Out-Null
  }
} catch {}


Write-Info "Single-port mode active: UI and API share ${ApiPort}."


Write-Host "Use Stop-Translator.ps1 to stop both processes." -ForegroundColor Green

