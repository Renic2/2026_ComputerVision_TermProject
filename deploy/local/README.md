# 프로그램으로 바로 실행하기 (PC · 개발용)

Docker 없이 파이썬으로 서버를 켠다. 개발하거나 발표 때 PC에서 잠깐 띄울 때 쓴다.

## 1. 준비 (처음 한 번)

```powershell
# 저장소 루트에서
python -m pip install -r requirements.txt
copy .env.example .env      # 그리고 .env 에 NAVER_CLIENT_ID 입력
```

## 2. 실행

| OS | 명령 |
|---|---|
| Windows | `powershell -ExecutionPolicy Bypass -File deploy\local\run.ps1` |
| Linux · macOS · Jetson | `bash deploy/local/run.sh` |

- 포트 변경: Windows `-Port 8080`, Linux `PORT=8080 bash deploy/local/run.sh`
- 패키지 설치까지 같이: Windows `-Install`, Linux `--install`

브라우저에서 `http://127.0.0.1:8000/` 을 연다.

## 3. 폰에서 쓰기

폰 카메라와 GPS는 HTTPS에서만 동작한다. 다른 창에서:

```powershell
tailscale serve --bg 8000      # 내 Tailscale 계정 기기(폰 등)에서만 접속: https://<컴퓨터이름>.<tailnet>.ts.net
```

누구나 접속하게 하려면 `tailscale serve` 대신 `tailscale funnel --bg 8000` (인터넷 공개 — 24시간 운영은 `deploy/docker` 권장).

## 참고

- 데이터는 `server/storage/`에 저장된다 (깃에 올라가지 않음, 위치는 `DRAIN_STORAGE_DIR`로 변경 가능)
- 업로드 횟수 제한 등 설정은 `.env`에서 바꾼다 (`.env.example` 참고)
- 코드는 Docker 방식과 같다. 실행 방법만 다르다
