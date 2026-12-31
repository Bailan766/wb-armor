param([switch]$Check, [switch]$SkipLogin, [switch]$NoStart)
# setup.ps1 - 一键安装（纯净 Windows）：winget 装 Python/Node -> bootstrap venv
#             -> python -m wbarmor adv setup（双线登录引导/生成配置/启动/自检）
# 没装过 CodeBuddy/WorkBuddy 也能跑；某条线没登录只 warn，不拖垮另一条。
$ErrorActionPreference = 'Continue'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

function Find-Python {
  foreach ($c in @('python', 'python3', 'py')) {
    $cmd = Get-Command $c -ErrorAction SilentlyContinue
    if ($cmd) {
      $ver = (& $cmd.Source -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null)
      if ($ver -and [version]$ver -ge [version]'3.10') { return $cmd.Source }
    }
  }
  return $null
}

function Find-Node {
  $cmd = Get-Command node -ErrorAction SilentlyContinue
  if ($cmd) {
    $ver = (& $cmd.Source --version 2>$null) -replace '^v', ''
    if ($ver -and [version]$ver -ge [version]'18.0') { return $cmd.Source }
  }
  $fallback = 'C:\Program Files\nodejs\node.exe'
  if (Test-Path $fallback) { return $fallback }
  return $null
}

function Refresh-Path {
  $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
              [Environment]::GetEnvironmentVariable('Path', 'User')
}

function Install-Winget([string]$Id, [string]$Label, [string]$Url) {
  $winget = Get-Command winget -ErrorAction SilentlyContinue
  if (-not $winget) {
    Write-Host "SETUP $Label missing and winget not found; install manually: $Url"
    Start-Process $Url
    return $false
  }
  Write-Host "SETUP installing $Label via winget ($Id) ..."
  & winget install --id $Id -e --silent --accept-package-agreements --accept-source-agreements
  Refresh-Path
  return $true
}

if ($Check) {
  Write-Host '== wb-armor setup plan (read-only) =='
  $py = Find-Python
  $node = Find-Node
  if ($py) {
    Write-Host "[skip] Python >=3.10: $py"
  } else {
    Write-Host '[run] Install Python 3.12 via winget (Python.Python.3.12)'
  }
  if ($node) {
    Write-Host "[skip] Node >=18: $node"
  } else {
    Write-Host '[run] Install Node LTS via winget (OpenJS.NodeJS.LTS)'
  }
  Write-Host '[run] Bootstrap venv and reverse-proxy dependencies'
  if ($py) {
    # Suppress bytecode writes as well as all installer/bootstrap side effects.
    $checkArgs = @('-B', '-m', 'wbarmor', 'adv', 'setup', '--check')
    if ($SkipLogin) { $checkArgs += '--skip-login' }
    if ($NoStart) { $checkArgs += '--no-start' }
    & $py @checkArgs
    exit $LASTEXITCODE
  }
  if ($SkipLogin) {
    Write-Host '[skip] Browser login (--skip-login)'
  } else {
    Write-Host '[run] Browser login for enabled upstreams (skip existing sessions)'
  }
  Write-Host '[run] Generate Codex config and config/dsh-wb.patch.yml'
  if ($NoStart) {
    Write-Host '[skip] Start services (--no-start)'
  } else {
    Write-Host '[run] Start services'
  }
  Write-Host '[run] Doctor checks'
  Write-Host '(-Check only displays the plan; no changes made)'
  exit 0
}

$py = Find-Python
if (-not $py) {
  Install-Winget 'Python.Python.3.12' 'Python 3.12' 'https://www.python.org/downloads/' | Out-Null
  $py = Find-Python
}
if (-not $py) {
  Write-Host 'SETUP fail: Python 3.10+ still not found. Install it, reopen this script.'
  exit 2
}
Write-Host "SETUP python=$py"

$node = Find-Node
if (-not $node) {
  Install-Winget 'OpenJS.NodeJS.LTS' 'Node.js LTS' 'https://nodejs.org/' | Out-Null
  $node = Find-Node
}
if (-not $node) {
  Write-Host 'SETUP warn: Node 18+ still not found; bridges (8790/8792) will not start.'
} else {
  Write-Host "SETUP node=$node"
}

# venv + 反代依赖（既有 bootstrap，幂等）
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root 'scripts\bootstrap.ps1')

$setupArgs = @('-m', 'wbarmor', 'adv', 'setup')
if ($SkipLogin) { $setupArgs += '--skip-login' }
if ($NoStart) { $setupArgs += '--no-start' }
& $py @setupArgs
exit $LASTEXITCODE
