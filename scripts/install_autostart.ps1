# 한 번만 실행: Windows 로그인 시 서버 자동 시작 + 바탕화면 바로가기 생성
$root = Split-Path -Parent $PSScriptRoot
$ws = New-Object -ComObject WScript.Shell

# 1) 시작프로그램에 등록 (관리자 권한 불필요)
$startup = [Environment]::GetFolderPath("Startup")
$lnk = $ws.CreateShortcut("$startup\기사생산현황 서버.lnk")
$lnk.TargetPath = "wscript.exe"
$lnk.Arguments = "`"$root\scripts\launcher.vbs`""
$lnk.WorkingDirectory = $root
$lnk.WindowStyle = 7
$lnk.Save()

# 2) 바탕화면 바로가기(브라우저로 열기)
$desk = [Environment]::GetFolderPath("Desktop")
"[InternetShortcut]`r`nURL=http://127.0.0.1:8000`r`n" | Set-Content "$desk\기사 생산현황.url" -Encoding ASCII

# 3) 지금 바로 서버 시작
& wscript.exe "$root\scripts\launcher.vbs"
Start-Sleep 4
if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
    Write-Host "서버 실행 중: http://127.0.0.1:8000"; Start-Process "http://127.0.0.1:8000"
} else { Write-Host "서버가 아직 시작되지 않았습니다. data\server.err.log 를 확인하세요." }
Write-Host "시작프로그램: $startup\기사생산현황 서버.lnk"
Write-Host "바탕화면: $desk\기사 생산현황.url"
