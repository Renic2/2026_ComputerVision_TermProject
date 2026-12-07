"""FastAPI 서버: 업로드 수신 → detect → postprocess → geo(묶기·판정) → results.json

실행 (저장소 루트에서):
    uvicorn server.main:app --host 127.0.0.1 --port 8000     (또는 deploy/local, deploy/docker 참고)
    tailscale serve --bg 8000        # → https://<컴퓨터이름>.<tailnet>.ts.net  (폰 위치 API는 HTTPS 필수)

페이지:  /  지도 + 사진 등록 팝업(업로드·촬영)
API:     POST /upload,  GET /results,  GET /thumb/{id}
"""
import html
import io
import os
import threading
import urllib.parse
from pathlib import Path

import cv2
import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image

from drain import geo
from drain.detect import LEAF_BEV_DIR, YoloSegDetector
from drain.postprocess import postprocess

from .security import SECURITY_HEADERS, RateLimiter, client_ip
from .storage import Store

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
STORAGE = Path(os.environ.get("DRAIN_STORAGE_DIR", ROOT / "server" / "storage"))
WEIGHTS = Path(os.environ.get("DRAIN_WEIGHTS", LEAF_BEV_DIR / "weights" / "best.pt"))

# 업로드 제한 (악의적이거나 실수로 큰 파일에 메모리가 터지지 않게)
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_PIXELS = 60_000_000
THUMB_LONG_SIDE = 640
THUMB_PAD = 0.25          # 크롭 여백 (배수구 bbox 대비)


def load_env(path: Path) -> dict:
    """.env 파일 (KEY=VALUE 줄) 읽기. 라이브러리 추가 없이 간단히."""
    env = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


ENV = {**load_env(ROOT / ".env"), **os.environ}
NAVER_CLIENT_ID = ENV.get("NAVER_CLIENT_ID", "")


def _env_int(name: str, default: int) -> int:
    try:
        return int(ENV.get(name, default))
    except ValueError:
        return default


# 공개 서비스용 제한 (임시값, .env로 조정. 0이면 그 제한은 끔)
UPLOAD_PER_MINUTE = _env_int("UPLOAD_PER_MINUTE", 5)        # IP당 분당 업로드
UPLOAD_PER_DAY = _env_int("UPLOAD_PER_DAY", 100)            # IP당 하루 업로드
UPLOAD_GLOBAL_PER_DAY = _env_int("UPLOAD_GLOBAL_PER_DAY", 1000)  # 전체 하루 업로드
INFER_WAIT_S = _env_int("INFER_WAIT_S", 60)                 # 추론 차례를 기다리는 최대 시간
TRUST_PROXY = ENV.get("TRUST_PROXY", "1") != "0"            # 프록시(tailscale 등) 뒤에서 X-Forwarded-For 사용

# 자동 API 문서(/docs, /redoc, /openapi.json)는 공개 서비스에 필요 없어서 끈다
app = FastAPI(title="빗물받이 개구율", docs_url=None, redoc_url=None, openapi_url=None)
store = Store(STORAGE)
limiter = RateLimiter(UPLOAD_PER_MINUTE, UPLOAD_PER_DAY, UPLOAD_GLOBAL_PER_DAY)
_infer_slot = threading.BoundedSemaphore(1)    # YOLO 추론은 한 번에 하나 (메모리 보호)


@app.middleware("http")
async def guard_and_headers(request, call_next):
    """① 너무 큰 업로드는 본문을 받기 전에 거절  ② 보안 헤더  ③ 페이지는 캐시 금지."""
    if request.url.path == "/upload":
        try:
            length = int(request.headers.get("content-length", "0"))
        except ValueError:
            length = 0
        if length > MAX_UPLOAD_BYTES + 1024 * 1024:     # multipart 헤더 여유 1MB
            return JSONResponse({"detail": "파일이 너무 커요 (최대 25MB)"}, status_code=413)
    response = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    if request.url.path == "/" or request.url.path.startswith(("/app", "/static")):
        response.headers["Cache-Control"] = "no-cache"
    return response

_detector = None
_det_lock = threading.Lock()


def get_detector():
    global _detector
    with _det_lock:
        if _detector is None:
            _detector = YoloSegDetector(str(WEIGHTS))
        return _detector


# ---------------------------------------------------------------- 처리
def decode_image(data: bytes) -> np.ndarray:
    try:
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
    except Exception:
        raise HTTPException(415, "이미지를 읽을 수 없어요 (JPEG/PNG만 지원, HEIC는 변환 필요)")
    if w * h > MAX_PIXELS:
        raise HTTPException(413, f"이미지가 너무 커요 ({w}x{h})")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)   # EXIF 회전 반영
    if img is None:
        raise HTTPException(415, "이미지를 디코딩할 수 없어요 (JPEG/PNG만 지원)")
    return img


def make_thumb(img: np.ndarray, mask: np.ndarray) -> bytes | None:
    """배수구 주변만 잘라 JPEG로 (EXIF 없음). 원본 대신 이것만 저장한다."""
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    px, py = int((x1 - x0) * THUMB_PAD), int((y1 - y0) * THUMB_PAD)
    h, w = img.shape[:2]
    crop = img[max(0, y0 - py):min(h, y1 + py + 1), max(0, x0 - px):min(w, x1 + px + 1)]
    s = min(1.0, THUMB_LONG_SIDE / max(crop.shape[:2]))
    if s < 1:
        crop = cv2.resize(crop, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return buf.tobytes() if ok else None


def _opt_float(v: str | None, name: str, lo: float, hi: float) -> float | None:
    if v is None or str(v).strip() == "":
        return None
    try:
        f = float(v)
    except ValueError:
        raise HTTPException(422, f"{name} 값이 숫자가 아니에요")
    if not (lo <= f <= hi) or f != f:
        raise HTTPException(422, f"{name} 범위를 벗어났어요")
    return f


def _r(v, n=3):
    return None if v is None else round(float(v), n)


@app.post("/upload")
def upload(request: Request, image: UploadFile = File(...), lat: str | None = Form(None),
           lon: str | None = Form(None), accuracy_m: str | None = Form(None), taken_at: str | None = Form(None),
           mode: str = Form("exif")):
    """multipart: image, lat, lon, accuracy_m, taken_at (+ mode: exif | live).
    lat/lon이 없으면 EXIF에서 읽는다. 원본은 메모리에서만 처리하고 디스크에 쓰지 않는다."""
    refused = limiter.check(client_ip(request, TRUST_PROXY))
    if refused:
        raise HTTPException(429, refused)
    data = image.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "파일이 너무 커요 (최대 25MB)")
    lat_f = _opt_float(lat, "lat", -90, 90)
    lon_f = _opt_float(lon, "lon", -180, 180)
    acc_f = _opt_float(accuracy_m, "accuracy_m", 0, 1e6)
    taken = (taken_at or "")[:40] or None

    source = "live" if mode == "live" else "client"
    if lat_f is None or lon_f is None:
        meta = geo.read_exif_meta(data)
        if meta["gps_status"] == "zeroed":
            raise HTTPException(422, "사진의 위치 정보가 업로드 과정에서 지워졌어요. 안드로이드(갤럭시 등)는 "
                                     "브라우저로 사진을 보낼 때 개인정보 보호를 위해 GPS 값을 지웁니다. "
                                     "원본 사진을 PC로 옮겨 PC 브라우저에서 올리거나, 현장이라면 '실시간 촬영'을 써 주세요.")
        if meta["lat"] is None:
            raise HTTPException(422, "사진에 GPS 정보가 없어요. 카메라 설정에서 '위치 태그'를 켜고 찍었는지 확인하거나, "
                                     "현장이라면 '실시간 촬영'을 써 주세요.")
        lat_f, lon_f, source = meta["lat"], meta["lon"], "exif"
        acc_f = acc_f if acc_f is not None else meta["accuracy_m"]
        taken = taken or meta["taken_at"]

    img = decode_image(data)
    del data
    if not _infer_slot.acquire(timeout=INFER_WAIT_S):
        raise HTTPException(503, "지금 분석 요청이 많아요. 잠시 뒤 다시 보내 주세요.")
    try:
        det = get_detector()(img)
        results = postprocess(det)
    finally:
        _infer_slot.release()
    leaf_present = det.leaf_mask is not None and bool(det.leaf_mask.any())
    obs = geo.judge_observation(results, leaf_present, store.has_group_near(lat_f, lon_f))

    drains = [dict(drain_id=r.drain_id, open_ratio=_r(r.open_ratio), open_ratio_rectified=_r(r.open_ratio_rectified),
                   confidence=_r(r.confidence), grade=r.grade, truncated=r.truncated) for r in results]
    gps = dict(lat=lat_f, lon=lon_f, accuracy_m=_r(acc_f, 1), source=source, mode=mode[:10])
    if obs is None:
        return dict(saved=False, message="배수구를 찾지 못했고, 근처에 등록된 배수구도 없어 기록하지 않았어요.",
                    gps=gps, drains=drains)

    thumb = None
    if obs["detected"]:
        chosen = next(r for r in results if r.drain_id == obs["drain_id"])
        thumb = make_thumb(img, chosen.mask)
    saved, group = store.add_observation(
        dict(obs, lat=lat_f, lon=lon_f, accuracy_m=acc_f, gps_source=source, mode=mode[:10], taken_at=taken),
        thumb)
    msg = "저장했어요." if group else "GPS 정확도가 낮아(±30m 초과) 저장만 하고 지도에는 표시하지 않아요."
    return dict(saved=True, held=saved["held"], message=msg, observation_id=saved["id"],
                observation=dict(grade=obs["grade"], open_ratio=_r(obs["open_ratio"]),
                                 open_ratio_rectified=_r(obs["open_ratio_rectified"]),
                                 confidence=_r(obs["confidence"]), detected=obs["detected"]),
                gps=gps, drains=drains, group=group)


@app.get("/results")
def results():
    return store.results()


@app.get("/thumb/{gid}")
def thumb(gid: int):
    p = store.thumb_path(gid)
    if p is None:
        raise HTTPException(404, "썸네일 없음")
    return FileResponse(p, media_type="image/jpeg")


# ---------------------------------------------------------------- 페이지
@app.get("/", response_class=HTMLResponse)
def index():
    """메인: 지도 + '사진 등록' 팝업. Client ID는 .env에서 읽어 템플릿에 넣는다 (저장소에는 넣지 않음)."""
    page = (WEB / "app" / "index.html").read_text(encoding="utf-8")
    script = ""
    if NAVER_CLIENT_ID:
        src = ("https://oapi.map.naver.com/openapi/v3/maps.js?ncpKeyId="
               + urllib.parse.quote(NAVER_CLIENT_ID, safe=""))
        script = f'<script src="{html.escape(src)}"></script>'
    return page.replace("<!--NAVER_MAPS_SCRIPT-->", script)


# 예전 주소(/capture/, /map/)로 들어와도 메인으로
@app.get("/capture")
@app.get("/capture/")
@app.get("/map")
@app.get("/map/")
def old_pages():
    return RedirectResponse("/")


app.mount("/app", StaticFiles(directory=WEB / "app"), name="app")
app.mount("/static", StaticFiles(directory=WEB / "common"), name="common")
