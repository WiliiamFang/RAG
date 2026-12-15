<#
  app.ps1 - start / stop / status for the verification instance.
  ASCII only: Windows PowerShell 5.1 reads UTF-8 without BOM as ANSI.
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet('start', 'stop', 'status')]
    [string]$Action = 'status'
)

$ErrorActionPreference = 'Stop'
$root = Resolve-Path (Join-Path $PSScriptRoot '..\..\..\..')
$verifyDir = Join-Path $root '.verify'
$logDir = Join-Path $verifyDir 'logs'
$stateFile = Join-Path $verifyDir 'state.json'
$backendDir = Join-Path $root 'ai_rag\fastapi-app'
$frontendDir = Join-Path $root 'ai_rag\vue'
$ports = @(9090, 5173)

function Get-State {
    if (-not (Test-Path $stateFile)) { return $null }
    try { return Get-Content $stateFile -Raw | ConvertFrom-Json } catch { return $null }
}

function Test-Alive([int]$ProcessId) {
    if (-not $ProcessId) { return $false }
    return $null -ne (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)
}

function Get-PortOwner([int]$Port) {
    $conn = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($conn) { return $conn.OwningProcess }
    return 0
}

function Test-Endpoint([string]$Url, [string]$Needle) {
    try {
        $res = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
        if ($res.StatusCode -ne 200) { return $false }
        if ($Needle -and ($res.Content -notmatch $Needle)) { return $false }
        return $true
    } catch { return $false }
}

function Wait-Ready([int]$TimeoutSeconds) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $api = Test-Endpoint 'http://localhost:9090/docs' 'openapi'
        $web = Test-Endpoint 'http://localhost:5173/' 'id="app"'
        if ($api -and $web) { return $true }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Show-Tail([string]$Path, [int]$Lines = 15) {
    if (Test-Path $Path) {
        Write-Output "--- tail of $Path ---"
        Get-Content $Path -Tail $Lines
    }
}

function Stop-All {
    $state = Get-State
    if (-not $state) {
        Write-Output 'no recorded instance (nothing to stop)'
        return
    }
    foreach ($id in @($state.backendPid, $state.frontendPid)) {
        if (Test-Alive ([int]$id)) {
            Write-Output "stopping process tree $id"
            & taskkill.exe /PID $id /T /F | Out-Null
        }
    }
    if ($state.chromePid -and (Test-Alive ([int]$state.chromePid))) {
        & taskkill.exe /PID ([int]$state.chromePid) /T /F | Out-Null
    }
    Remove-Item $stateFile -Force -ErrorAction SilentlyContinue
    Write-Output 'stopped'
}

if ($Action -eq 'stop') {
    Stop-All
    exit 0
}

if ($Action -eq 'status') {
    $state = Get-State
    if (-not $state) { Write-Output 'state: not launched' } else {
        Write-Output ("state: backend={0} frontend={1} startedAt={2}" -f $state.backendPid, $state.frontendPid, $state.startedAt)
    }
    Write-Output ("api  {0} (owner {1})" -f (Test-Endpoint 'http://localhost:9090/docs' 'openapi'), (Get-PortOwner 9090))
    Write-Output ("web  {0} (owner {1})" -f (Test-Endpoint 'http://localhost:5173/' 'id="app"'), (Get-PortOwner 5173))
    exit 0
}

# start
$state = Get-State
if ($state -and ((Test-Alive ([int]$state.backendPid)) -or (Test-Alive ([int]$state.frontendPid)))) {
    Write-Output 'already running (state.json)'
    exit 0
}

foreach ($port in $ports) {
    $owner = Get-PortOwner $port
    if ($owner -ne 0) {
        Write-Output "port $port is already held by PID $owner which this skill did not start; stop it first or use another instance"
        exit 1
    }
}

if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir -Force | Out-Null }
$python = Join-Path $backendDir '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { Write-Output "python venv missing: $python"; exit 1 }

Write-Output 'starting backend (uvicorn reload)...'
$backend = Start-Process -FilePath $python -ArgumentList 'main.py' -WorkingDirectory $backendDir `
    -RedirectStandardOutput (Join-Path $logDir 'backend.out.log') `
    -RedirectStandardError (Join-Path $logDir 'backend.err.log') `
    -WindowStyle Hidden -PassThru

Write-Output 'starting frontend (vite)...'
$frontend = Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', 'npm run dev' -WorkingDirectory $frontendDir `
    -RedirectStandardOutput (Join-Path $logDir 'frontend.out.log') `
    -RedirectStandardError (Join-Path $logDir 'frontend.err.log') `
    -WindowStyle Hidden -PassThru

$state = [pscustomobject]@{
    backendPid  = $backend.Id
    frontendPid = $frontend.Id
    startedAt   = (Get-Date).ToString('o')
    ports       = $ports
}
$state | ConvertTo-Json | Set-Content -Path $stateFile -Encoding ASCII

if (-not (Wait-Ready 120)) {
    Write-Output 'instance did not become ready within 120s'
    Show-Tail (Join-Path $logDir 'backend.err.log')
    Show-Tail (Join-Path $logDir 'backend.out.log')
    Show-Tail (Join-Path $logDir 'frontend.out.log')
    Stop-All
    exit 1
}

Write-Output ("ready: api http://localhost:9090/docs , web http://localhost:5173/ (backend {0}, frontend {1})" -f $backend.Id, $frontend.Id)
