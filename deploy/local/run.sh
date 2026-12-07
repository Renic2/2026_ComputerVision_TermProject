#!/usr/bin/env bash
# 빗물받이 서버를 바로 실행 (Linux · macOS · Jetson 직접 실행)
#   bash deploy/local/run.sh              # 실행
#   bash deploy/local/run.sh --install    # 패키지 설치 후 실행
#   PORT=8080 bash deploy/local/run.sh
set -euo pipefail
PORT="${PORT:-8000}"
cd "$(dirname "$0")/../.."

if [ "${1:-}" = "--install" ]; then
  python3 -m pip install -r requirements.txt
fi
if [ ! -f .env ]; then
  echo ".env 파일이 없어요. .env.example 을 .env 로 복사하고 NAVER_CLIENT_ID 를 넣으면 지도가 보여요."
fi

echo
echo "  브라우저 : http://127.0.0.1:${PORT}/"
echo "  폰 (같은 Tailscale 계정) : 다른 창에서  tailscale serve --bg ${PORT}"
echo "  끄기 : Ctrl+C"
echo
exec python3 -m uvicorn server.main:app --host 127.0.0.1 --port "${PORT}" --no-server-header
