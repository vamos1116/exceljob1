# 서버를 숨김 창으로 시작한다. 이미 떠 있으면 아무것도 하지 않는다.
$root = Split-Path -Parent $PSScriptRoot
$port = 8000
if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { exit 0 }
Set-Location $root
New-Item -ItemType Directory -Force "$root\data" | Out-Null
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    python -m venv "$root\.venv"
    & $py -m pip install -q -r "$root\requirements.txt"
}
Start-Process -WindowStyle Hidden -FilePath $py `
    -ArgumentList "-m","uvicorn","app.main:app","--host","127.0.0.1","--port","$port" `
    -WorkingDirectory $root `
    -RedirectStandardOutput "$root\data\server.log" -RedirectStandardError "$root\data\server.err.log"
