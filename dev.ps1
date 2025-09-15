param(
  [ValidateSet('dev','preview')]
  [string]$Mode = 'preview',
  [int]$Port = 3001,
  [int]$FrontendPort = 0
)

$ErrorActionPreference = 'Stop'

function Write-Info($msg) { Write-Host $msg -ForegroundColor Cyan }
function Write-Warn($msg) { Write-Host $msg -ForegroundColor Yellow }
function Write-Err($msg)  { Write-Host $msg -ForegroundColor Red }

# Resolve repo root from this script location
$root = $PSScriptRoot
if (-not $root) { $root = Split-Path -Parent $MyInvocation.MyCommand.Path }
$serverDir = Join-Path $root 'server'
$appDir    = Join-Path $root 'app'

# Determine frontend port (default per mode)
if ($FrontendPort -gt 0) {
  $fePort = $FrontendPort
} else {
  $fePort = if ($Mode -eq 'preview') { 5174 } else { 5173 }
}

function Resolve-Npm() {
  $npmCmd = (Get-Command 'npm.cmd' -ErrorAction SilentlyContinue | Select-Object -First 1).Source
  if (-not $npmCmd) {
    $npmCmd = (Get-Command 'npm' -ErrorAction SilentlyContinue | Select-Object -First 1).Source
  }
  if (-not $npmCmd) {
    Write-Err "'npm' not found in PATH. Install Node.js/npm and try again."
    exit 127
  }
  return $npmCmd
}

function Free-Port([int]$p) {
  try {
    $conns = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
  } catch { $conns = @() }
  if ($conns) {
    $pids = $conns | Select-Object -ExpandProperty OwningProcess -Unique
    if ($pids) {
      Write-Warn ("Port {0} in use by: {1}. Sending SIGTERM..." -f $p, ($pids -join ', '))
      foreach ($procId in $pids) {
        try { Stop-Process -Id $procId -ErrorAction SilentlyContinue } catch {}
      }
      # brief wait up to ~3s
      $deadline = (Get-Date).AddSeconds(3)
      while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 300
        try {
          $still = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
        } catch { $still = @() }
        if (-not $still) { break }
      }
      try { $still = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue } catch { $still = @() }
      if ($still) {
        Write-Warn ("Port {0} still busy. Sending SIGKILL..." -f $p)
        foreach ($procId in $pids) {
          try { Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue } catch {}
        }
      }
    }
  }
}

function Test-Port([int]$p) {
  try {
    $client = New-Object System.Net.Sockets.TcpClient
    $async  = $client.BeginConnect('127.0.0.1', $p, $null, $null)
    $ok     = $async.AsyncWaitHandle.WaitOne(200)
    if ($ok) { $client.EndConnect($async) }
    $client.Close()
    return $ok
  } catch { return $false }
}

function Wait-For-Port([int]$p, [int]$timeoutSec = 60) {
  $deadline = (Get-Date).AddSeconds($timeoutSec)
  while ((Get-Date) -lt $deadline) {
    if (Test-Port $p) { return $true }
    Start-Sleep -Milliseconds 300
  }
  return $false
}

$NpmPath = Resolve-Npm

if ($Mode -eq 'preview') {
  Write-Info 'Starting backend (server) and Vite preview (built app)...'
} else {
  Write-Info 'Starting backend (server) and Vite (dev)...'
}

# Free backend port then start server
Free-Port -p $Port

$env:PORT = "$Port"
# Prefer a broadly available Python alias if none set
if (-not $env:PYTHON_BIN) { $env:PYTHON_BIN = 'python' }
$backend = Start-Process -FilePath $NpmPath -ArgumentList 'start' -WorkingDirectory $serverDir -PassThru -NoNewWindow

try {
  if ($Mode -eq 'preview') {
    Write-Info 'Building frontend for preview...'
    Push-Location $appDir
    try {
      $env:VITE_API_BASE = "http://127.0.0.1:$Port"
      & $NpmPath run build
    } finally { Pop-Location }

    # Start preview on strict port 5174
    Free-Port -p $fePort
    if ($fePort -eq 5174) {
      $frontend = Start-Process -FilePath $NpmPath -ArgumentList 'run','preview:local' -WorkingDirectory $appDir -PassThru -NoNewWindow
    } else {
      # Use npm exec to run vite preview with a custom port
      $frontend = Start-Process -FilePath $NpmPath -ArgumentList 'exec','vite','--','preview','--host','127.0.0.1','--port',"$fePort",'--strictPort' -WorkingDirectory $appDir -PassThru -NoNewWindow
    }
    Write-Info ("Waiting for preview server on http://127.0.0.1:{0} ..." -f $fePort)
    if (Wait-For-Port -p $fePort -timeoutSec 60) {
      Write-Host ("Frontend (preview): http://127.0.0.1:{0}/" -f $fePort)
      Start-Process ("microsoft-edge:http://127.0.0.1:{0}/" -f $fePort) | Out-Null
    } else {
      Write-Warn 'Preview did not bind to 5174 within timeout.'
    }
  } else {
    # Dev server on strict port 5173 and host 127.0.0.1
    Free-Port -p $fePort
    $frontend = Start-Process -FilePath $NpmPath -ArgumentList 'run','dev','--','--host','127.0.0.1','--port',"$fePort",'--strictPort' -WorkingDirectory $appDir -PassThru -NoNewWindow
    Write-Info ("Waiting for dev server on http://127.0.0.1:{0} ..." -f $fePort)
    if (Wait-For-Port -p $fePort -timeoutSec 120) {
      Write-Host ("Frontend (dev): http://127.0.0.1:{0}/" -f $fePort)
      Start-Process ("microsoft-edge:http://127.0.0.1:{0}/" -f $fePort) | Out-Null
    } else {
      Write-Warn 'Dev server did not bind to 5173 within timeout.'
    }
  }

  # Wait for either process to exit (compatible with Windows PowerShell 5.1)
  try {
    while ($true) {
      $bExited = $false
      $fExited = $false
      if ($backend -and ($backend.HasExited)) { $bExited = $true }
      if ($frontend -and ($frontend.HasExited)) { $fExited = $true }
      if ($bExited -or $fExited) { break }
      Start-Sleep -Milliseconds 300
    }
  } finally {
    Write-Host "`nShutting down..."
    foreach ($p in @($backend, $frontend)) {
      if ($p -and -not $p.HasExited) {
        try { Stop-Process -Id $p.Id -ErrorAction SilentlyContinue } catch {}
      }
    }
  }
} catch {
  Write-Err $_
  throw
}
