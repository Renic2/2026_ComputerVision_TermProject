"""GPS 추출, 같은 빗물받이 묶기, 판정 (docs/SPEC.md 5절).

카메라·서버와 무관한 순수 함수만 둔다. 저장은 server/ 쪽에서 한다.
"""
import io
import math
from datetime import datetime
from pathlib import Path

from PIL import Image

from . import config as C
from .schema import DrainResult

GPS_IFD = 0x8825
EXIF_IFD = 0x8769
DETERMINED = ("Open", "Semi-Closed", "Closed")
UNKNOWN = "Unknown"     # 판정 불가 (미검출 + leaf 없음) → 지도에서 회색


# ---------------------------------------------------------------- EXIF
def _open(src) -> Image.Image:
    if isinstance(src, (bytes, bytearray)):
        return Image.open(io.BytesIO(src))
    return Image.open(Path(src))


def _dms(v) -> float:
    d, m, s = (float(x) for x in v)
    return d + m / 60.0 + s / 3600.0


def read_exif_meta(src) -> dict:
    """EXIF에서 lat, lon, accuracy_m(GPSHPositioningError), taken_at(DateTimeOriginal)을 읽는다.
    없는 값은 None. src: 파일 경로 또는 bytes. 픽셀은 디코딩하지 않는다.

    gps_status:
      "ok"      위치를 읽음
      "zeroed"  GPS 태그는 있는데 값이 0(또는 0/0)으로 지워져 있음
                → 안드로이드 10+가 위치 권한(ACCESS_MEDIA_LOCATION) 없는 앱(브라우저 포함)에
                  사진을 넘길 때 위치 값을 지운 경우. 서버에서는 복구할 수 없다.
      "missing" GPS 태그 자체가 없음 (위치 저장을 끄고 찍었거나, 편집·전송 중 메타데이터가 빠짐)
    """
    out = dict(lat=None, lon=None, accuracy_m=None, taken_at=None, gps_status="missing")
    try:
        with _open(src) as im:
            exif = im.getexif()
            gps = exif.get_ifd(GPS_IFD)
            sub = exif.get_ifd(EXIF_IFD)
    except Exception:
        return out
    if 2 in gps or 4 in gps:
        out["gps_status"] = "zeroed"
    try:
        lat, lon = _dms(gps[2]), _dms(gps[4])
        if str(gps.get(1, "N")).upper().startswith("S"):
            lat = -lat
        if str(gps.get(3, "E")).upper().startswith("W"):
            lon = -lon
        if -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0):   # NaN도 여기서 걸러짐
            out["lat"], out["lon"], out["gps_status"] = lat, lon, "ok"
    except Exception:
        pass
    try:
        if 31 in gps:
            out["accuracy_m"] = float(gps[31])
    except Exception:
        pass
    raw = sub.get(36867) or exif.get(306)      # DateTimeOriginal, 없으면 DateTime
    if raw:
        try:
            out["taken_at"] = datetime.strptime(str(raw).strip(), "%Y:%m:%d %H:%M:%S").isoformat()
        except ValueError:
            pass
    return out


def read_exif_gps(src) -> tuple[float, float] | None:
    m = read_exif_meta(src)
    return (m["lat"], m["lon"]) if m["lat"] is not None else None


# ---------------------------------------------------------------- 거리·묶기
def haversine_m(lat1, lon1, lat2, lon2) -> float:
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def group_center(observations: list[dict]) -> tuple[float, float]:
    """그룹 대표 좌표 = 관측 좌표 평균."""
    n = len(observations)
    return sum(o["lat"] for o in observations) / n, sum(o["lon"] for o in observations) / n


def find_group(groups: list[dict], lat: float, lon: float, radius_m: float = C.GROUP_RADIUS_M):
    """반경 안에서 대표 좌표가 가장 가까운 그룹 (없으면 None). group: {"lat", "lon", ...}"""
    best, best_d = None, radius_m
    for g in groups:
        d = haversine_m(lat, lon, g["lat"], g["lon"])
        if d <= best_d:
            best, best_d = g, d
    return best


# ---------------------------------------------------------------- 판정
def judge_observation(results: list[DrainResult], leaf_present: bool, near_existing: bool) -> dict | None:
    """사진 한 장 → 관측 하나 (SPEC 5절 판정 규칙).

    - 검출됨: confidence가 가장 높은 배수구 하나를 쓴다 (사진 한 장 = 위치 하나).
      confidence가 낮으면 postprocess.grade()가 이미 "Uncertain"으로 둔다.
    - 미검출 + 기존 위치 근처 + 사진에 leaf 있음 → "Closed", open_ratio 0
    - 미검출 + 기존 위치 근처 + leaf 없음 → "Unknown" (판정 불가)
    - 미검출 + 근처에 기존 위치 없음 → None (기록하지 않음)
    """
    if results:
        best = max(results, key=lambda r: r.confidence)
        return dict(detected=True, drain_id=best.drain_id, open_ratio=best.open_ratio,
                    open_ratio_rectified=best.open_ratio_rectified, confidence=best.confidence,
                    grade=best.grade, truncated=best.truncated)
    if not near_existing:
        return None
    if leaf_present:
        return dict(detected=False, drain_id=None, open_ratio=0.0, open_ratio_rectified=None,
                    confidence=None, grade="Closed", truncated=False)
    return dict(detected=False, drain_id=None, open_ratio=None, open_ratio_rectified=None,
                confidence=None, grade=UNKNOWN, truncated=False)


def summarize_group(observations: list[dict]) -> dict:
    """그룹 요약: 좌표 평균, 개구율은 판정된 관측 중 최솟값 (그 관측의 등급·신뢰도를 따른다).
    판정된 관측이 없으면 Uncertain(있으면) 또는 Unknown."""
    lat, lon = group_center(observations)
    determined = [o for o in observations if o["grade"] in DETERMINED and o["open_ratio"] is not None]
    if determined:
        worst = min(determined, key=lambda o: o["open_ratio"])
        open_ratio, grade, conf = worst["open_ratio"], worst["grade"], worst["confidence"]
    else:
        open_ratio, conf = None, None
        grade = "Uncertain" if any(o["grade"] == "Uncertain" for o in observations) else UNKNOWN
    return dict(lat=lat, lon=lon, open_ratio=open_ratio, grade=grade, confidence=conf,
                n_obs=len(observations))
