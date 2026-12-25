# 国内版 CodeBuddy 反代（8789）：与国际版 8788 同时跑，模型 id 用 cn/ 前缀区分。
# session 默认 ~/.codebuddy-session.json（国内版登录态，与国际版分开存）。
$GW = Join-Path (Split-Path -Parent $PSScriptRoot) 'gw\workbuddy2api'
$PY = Join-Path $GW '.venv\Scripts\python.exe'
Set-Location (Join-Path $GW 'server')
& $PY codebuddy_proxy.py --port 8789 `
  --endpoint https://copilot.tencent.com `
  --platform VSCode `
  --session-file (Join-Path $env:USERPROFILE '.codebuddy-session.json') `
  --log-file (Join-Path $GW 'logs\proxy-cn.jsonl')
