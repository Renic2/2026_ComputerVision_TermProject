# Docker로 운영하기 (Jetson AGX Orin · 24시간 공개)

Jetson에서 컨테이너로 서버를 띄우고, Tailscale Funnel로 `https://…ts.net` 주소를 붙여 누구나 접속하게 한다.

```
[누구나 브라우저] ──HTTPS──▶ Tailscale Funnel ──▶ Jetson 127.0.0.1:8000 ──▶ 컨테이너 (서버 + YOLO, GPU)
                                                                          └─ 볼륨 drain_drain-data (/data)
```

공유기 포트를 열지 않는다. 서버는 Jetson 안(127.0.0.1)에만 열리고, 외부 접속은 Funnel만 통과한다.

---

## 1. JetPack 버전 확인

```bash
cat /etc/nv_tegra_release        # R36.x → JetPack 6 (기본값 그대로),  R35.x → JetPack 5
```

- JetPack 5라면 빌드할 때 `BASE_IMAGE=ultralytics/ultralytics:latest-jetson-jetpack5` 를 앞에 붙인다 (3번 참고)
- JetPack 7.x(Orin)용 Ultralytics 공식 이미지는 아직 없다 → 그 경우 `deploy/local` 방식으로 실행

## 2. Docker 준비

```bash
docker --version && docker compose version
docker info | grep -i runtimes            # nvidia 가 보여야 GPU 사용 가능
sudo usermod -aG docker $USER             # sudo 없이 docker 쓰기 (다시 로그인)
```

Docker가 없으면 `sudo apt install docker.io docker-compose-v2`, nvidia 런타임이 없으면 `sudo apt install nvidia-container` (JetPack 구성 요소).

## 3. 코드 받고 실행

```bash
git clone https://github.com/Renic2/2026_ComputerVision_TermProject.git
cd 2026_ComputerVision_TermProject
cp .env.example .env
nano .env                                  # NAVER_CLIENT_ID 입력 (나머지는 기본값)

docker compose -f deploy/docker/docker-compose.yml up -d --build
# JetPack 5:  BASE_IMAGE=ultralytics/ultralytics:latest-jetson-jetpack5 docker compose -f deploy/docker/docker-compose.yml up -d --build
```

첫 빌드는 베이스 이미지(수 GB)를 받느라 오래 걸린다.

## 4. 동작 확인

```bash
curl -s http://127.0.0.1:8000/results | head -c 200         # [] 또는 목록이 나오면 OK
docker exec drain-web python -c "import torch; print('GPU:', torch.cuda.is_available())"
docker compose -f deploy/docker/docker-compose.yml logs -f   # 로그 (Ctrl+C로 빠져나옴)
```

**GPU: False 일 때** — 일반 사용자 권한으로 GPU 장치를 못 여는 경우다. CPU로도 동작은 하지만 느리다.
`docker-compose.yml`의 `group_add` 아래에 `user: "0:0"`(root 실행)을 추가하고 다시 `up -d` 한다.
(보안상 일반 사용자가 낫기 때문에 기본값은 일반 사용자)

## 5. 인터넷에 공개 (Tailscale Funnel)

```bash
curl -fsSL https://tailscale.com/install.sh | sh     # 설치 (이미 있으면 생략)
sudo tailscale up                                     # 로그인 (PC·폰과 같은 계정)
sudo tailscale funnel --bg 8000                       # 공개 시작
tailscale funnel status                               # 공개 주소 확인 → https://<기기이름>.<tailnet>.ts.net
```

- 처음 실행하면 Funnel 사용 허용 링크가 나온다 → 브라우저에서 열어 허용 (관리 콘솔에서 HTTPS 인증서와 Funnel이 켜짐)
- `--bg`로 켜면 재부팅 후에도 유지된다
- 공개 중단: `sudo tailscale funnel reset`

## 6. 네이버 지도 주소 등록

네이버 클라우드 콘솔 → Maps → Application → **Web 서비스 URL**에 공개 주소 `https://<기기이름>.<tailnet>.ts.net` 추가.
등록 전에는 지도 대신 "인증 실패" 안내와 목록만 보인다.

---

## 운영

| 할 일 | 명령 |
|---|---|
| 코드 업데이트 | `git pull && docker compose -f deploy/docker/docker-compose.yml up -d --build` |
| 중지 / 시작 | `docker compose -f deploy/docker/docker-compose.yml stop` / `start` |
| 데이터 백업 | `docker run --rm -v drain_drain-data:/data -v "$PWD":/backup alpine tar czf /backup/drain-backup.tgz -C /data .` |
| 데이터 초기화 | `docker compose -f deploy/docker/docker-compose.yml down -v` (**볼륨 삭제, 되돌릴 수 없음**) |

기존 PC의 `server/storage` 데이터를 옮기려면 그 폴더를 Jetson 저장소 위치에 복사한 뒤:

```bash
docker run --rm -v drain_drain-data:/data -v "$PWD/server/storage":/src alpine \
  sh -c "cp -r /src/. /data/ && chown -R 10001:10001 /data"
```

## 보안 설정 요약

| 항목 | 내용 |
|---|---|
| 외부 노출 | 포트포워딩 없음, Funnel(HTTPS)만 통과. 컨테이너 포트는 `127.0.0.1`에만 열림 |
| 업로드 남용 | IP당 분당 5회 · 하루 100회, 전체 하루 1000회 (`.env`로 조정) |
| 서버 과부하 | YOLO 추론은 한 번에 하나, 60초 넘게 밀리면 "잠시 뒤 다시" 응답 |
| 큰 파일 | 25MB 초과는 본문을 받기 전에 거절, 6천만 화소 초과 거절 |
| 컨테이너 | 일반 사용자 실행, 읽기 전용 파일 시스템, 권한(capability) 전부 제거, 메모리 8GB 제한 |
| 비밀값 | `.env`는 이미지에 들어가지 않고 실행할 때만 주입 |
| 기타 | API 자동 문서(`/docs`) 끔, 보안 헤더, 원본 사진 미저장 |

**공개 범위:** 지도 보기와 사진 등록 모두 누구나 가능. 지도에 촬영 위치와 썸네일이 공개되므로 사람 얼굴·차량 번호판이 찍힌 사진은 올리지 않도록 안내한다.
