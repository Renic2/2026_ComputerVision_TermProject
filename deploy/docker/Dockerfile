# 빗물받이 개구율 웹 서비스 — NVIDIA Jetson (ARM64, JetPack 6) 용 이미지
#
# 빌드는 저장소 루트를 context로 (docker-compose.yml이 알아서 지정):
#   docker compose -f deploy/docker/docker-compose.yml up -d --build
#
# 베이스: Ultralytics 공식 Jetson 이미지 (CUDA용 PyTorch · OpenCV · ultralytics 포함)
#   JetPack 6.x → ultralytics/ultralytics:latest-jetson-jetpack6 (기본값)
#   JetPack 5.x → ultralytics/ultralytics:latest-jetson-jetpack5
ARG BASE=ultralytics/ultralytics:latest-jetson-jetpack6
FROM ${BASE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    YOLO_CONFIG_DIR=/tmp/ultralytics \
    MPLCONFIGDIR=/tmp/matplotlib \
    DRAIN_STORAGE_DIR=/data \
    TRUST_PROXY=1

# 웹 서버 패키지만 추가 (torch · opencv · ultralytics는 베이스 이미지 것을 그대로 쓴다)
RUN pip install --no-cache-dir "fastapi>=0.110" "uvicorn>=0.29" "python-multipart>=0.0.9"

# 한글 폰트 (leaf_bev visualize.py 격자 이미지 제목용. 없으면 영어로 나온다)
RUN apt-get update && apt-get install -y --no-install-recommends fonts-nanum \
 && rm -rf /var/lib/apt/lists/*

# 관리자(root)가 아닌 전용 사용자로 실행. GPU 장치 접근을 위해 video 그룹에 넣는다.
RUN useradd --create-home --uid 10001 --groups video app \
 && mkdir -p /data \
 && chown app:app /data

WORKDIR /srv/app
# 필요한 코드와 모델만 명시해서 복사 (.env · 저장 데이터 · 원본 사진은 이미지에 들어가지 않는다)
COPY drain/*.py                 drain/
COPY server/*.py                server/
COPY web/                       web/
COPY leaf_bev/src/*.py          leaf_bev/src/
COPY leaf_bev/weights/best.pt   leaf_bev/weights/

USER app
EXPOSE 8000

HEALTHCHECK --interval=60s --timeout=5s --start-period=60s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/results', timeout=4)"

CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-server-header"]
