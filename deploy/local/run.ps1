# 빗물받이 서버를 PC에서 바로 실행 (Windows PowerShell)
#   powershell -ExecutionPolicy Bypass -File deploy\local\run.ps1            # 실행
#   powershell -ExecutionPolicy Bypass -File deploy\local\run.ps1 -Install   # 패키지 설치 후 실행
#   powershell -ExecutionPolicy Bypass -File deploy\local\run.ps1 -Port 8080
param(
    [int]$Port = 8000,
    [switch]$Install
)
$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root

if ($Install) {
    python -m pip install -r requirements.txt
}
if (-not (Test-Path ".env")) {
    Write-Host ".env 파일이 없어요. .env.example 을 .env 로 복사하고 NAVER_CLIENT_ID 를 넣으면 지도가 보여요." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "  PC 브라우저 : http://127.0.0.1:$Port/"
Write-Host "  폰 (같은 Tailscale 계정) : 다른 창에서  tailscale serve --bg $Port"
Write-Host "  끄기 : Ctrl+C"
Write-Host ""
python -m uvicorn server.main:app --host 127.0.0.1 --port $Port --no-server-header
