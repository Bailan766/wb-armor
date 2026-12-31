param([switch]$SkipExe)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path (Join-Path $Root 'package.json'))) { $Root = $PSScriptRoot }
$pkg = Get-Content (Join-Path $Root 'package.json') -Raw | ConvertFrom-Json
$ver = $pkg.version
$stage = Join-Path $Root ("dist\wb-armor-$ver")
$zip = Join-Path $Root ("dist\wb-armor-$ver.zip")
$notes = Join-Path $Root ("dist\wb-armor-$ver\RELEASE-NOTES.md")

Write-Host "== build release $ver =="
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $stage | Out-Null

# 1) stage source only; local browser profiles and client state are never released.
$xd = @('.git','dist','build','node_modules','.venv','__pycache__','logs',
        'browser-profile','.pytest_cache','.mypy_cache','.ruff_cache','.claude')
$xf = @('ig5-debug.log*','*.log','*.jsonl','*.pyc','*.bak','*.backup','*.tmp','*.wbarmor-*.bak','wb-armor.exe',
        '.env','.env.*','*session*.json','*device-token*.json','.payload','.wbarmor-ui.json*',
        '.release-notes-*.md','dsh-wb.patch.yml','Thumbs.db','.DS_Store')
$sourceDirs = @('wbarmor','gui','src','gw','scripts','lib','config','vendor','tests','dev','attic')
foreach ($dir in $sourceDirs) {
  $source = Join-Path $Root $dir
  if (-not (Test-Path $source)) { continue }
  $copyArgs = @($source, (Join-Path $stage $dir), '/E', '/NFL', '/NDL', '/NJH', '/NJS', '/NP', '/XJ', '/XD') + $xd + @('/XF') + $xf
  & robocopy @copyArgs | Out-Null
  if ($LASTEXITCODE -ge 8) { throw "robocopy failed for ${dir}: $LASTEXITCODE" }
}
foreach ($name in @('package.json','README.md','LICENSE','CREDITS.md','.gitignore','.gitmodules',
                     '一键安装.cmd','一键打开Codex.cmd','启动.cmd')) {
  Copy-Item -LiteralPath (Join-Path $Root $name) -Destination $stage
}
# 3) optional prebuilt launcher
if (-not $SkipExe) {
  $exe = Join-Path $Root 'dist\wb-armor.exe'
  if (Test-Path $exe) {
    New-Item -ItemType Directory -Force -Path (Join-Path $stage 'bin') | Out-Null
    Copy-Item $exe (Join-Path $stage 'bin\wb-armor.exe') -Force
  }
}

# 4) version + notes
Set-Content -Path (Join-Path $stage 'VERSION.txt') -Value $ver -Encoding ascii
$notesLines = @(
  ('# wb-armor ' + $ver),
  '',
  'Contents: src/ (ig5-bridge 8790, opencode-bridge 8792), scripts/ (start, supervisor, armor, verify, dsh setup),',
  'gui/ (tk console), config/ (catalog + dsh patch samples), dev/ (doctor, repair, fix-window, probe-tools), bin/ (optional exe).',
  '',
  'Install:',
  '  1) unzip to your project directory',
  '  2) run 一键安装.cmd to install dependencies and configure clients',
  '  3) manual deploy: python -m wbarmor deploy codex (or deploy dsh for DSH)',
  '  4) start: 启动.cmd  (or python -m wbarmor start)',
  '',
  ('Fixes in ' + $ver + ':'),
  '  - guided login, client selection, custom API port and backed-up deployment',
  '  - read-only setup.ps1 -Check before any install or bootstrap',
  '  - consistent package, Python, GUI and README versions',
  '  - current deploy CLI commands and DSH patch-only documentation',
  '  - pinned runtime and transitive dependencies, checked for Python 3.10 compatibility',
  '  - removed machine-specific payload fallback and corrected rollback instructions',
  '  - SSE terminal event tracking across chunks without false interrupted-stream errors',
  '  - source-only release packaging excludes browser profiles, sessions and local config',
  '',
  'Validation:',
  '  - 77 tests passed; pip check and real non-streaming Responses inference passed',
  '  - Codex CLI end-to-end inference FAILED: upstream rejected client channel verification',
  '  - API health and model listing success do not establish Codex compatibility',
  '',
  'This source package requires Python and Node.js. No standalone launcher EXE is included unless provided in bin/.'
)
$notesLines | Set-Content -Path $notes -Encoding utf8


# 5) manifest
$files = Get-ChildItem $stage -Recurse -File | Where-Object { $_.Name -ne 'MANIFEST.sha256' }
$lines = foreach ($f in $files) {
  $h = (Get-FileHash $f.FullName -Algorithm SHA256).Hash.ToLower()
  '{0}  {1}' -f $h, $f.FullName.Substring($stage.Length + 1).Replace('\', '/')
}
[IO.File]::WriteAllLines((Join-Path $stage 'MANIFEST.sha256'), [string[]]$lines, (New-Object System.Text.UTF8Encoding($false)))

# 6) zip
if (Test-Path $zip) { Remove-Item $zip -Force }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory($stage, $zip, [IO.Compression.CompressionLevel]::Optimal, $false)
$zipInfo = Get-Item $zip
$zipHash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()

'RELEASE {0} files={1} zip={2}MB sha256={3}' -f $ver, (($files.Count) + 1), [math]::Round($zipInfo.Length / 1MB, 2), $zipHash
