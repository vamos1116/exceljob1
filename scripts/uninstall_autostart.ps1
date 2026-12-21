# 자동 시작을 해제하고 실행 중인 서버를 종료한다
Remove-Item "$([Environment]::GetFolderPath('Startup'))\기사생산현황 서버.lnk" -ErrorAction SilentlyContinue
Remove-Item "$([Environment]::GetFolderPath('Desktop'))\기사 생산현황.url" -ErrorAction SilentlyContinue
Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
Write-Host "자동 실행을 해제했습니다."
