"""
② 배수구 검출 + 연석 기하 제약 (제안서 2단계: YOLO + Canny·HoughLinesP)

로봇은 우측 통행으로 오른쪽 연석을 따라 달리므로, 진짜 빗물받이라면
  "배수구 바로 오른쪽에, 배수구보다 길게 이어지는 곧은 연석 경계선"이 있어야 한다.

배수구(YOLO 검출)마다
  1) 배수구 주변 ROI에서만 Canny 엣지 → HoughLinesP 선분 검출
     (사진 전체에서 찾으면 차선·횡단보도처럼 더 길고 뚜렷한 선에 후보를 뺏김)
  2) 같은 직선 위 선분을 하나로 묶음 (낙엽에 끊긴 연석도 한 직선으로)
  3) 아래 조건을 모두 만족하는 직선이 있으면 통과
     - side     : 배수구 중심 기준 오른쪽(설정 가능)에 있음
     - distance : 배수구 중심~직선 거리 ≤ dist_ratio × 배수구 긴 변
     - angle    : 배수구 네 변 중 하나와 각도 차 ≤ max_angle
                  (원근 변환은 평행성을 보존하지 않으므로 '대략 나란함'만 확인)
     - extend   : 직선이 배수구 양 끝보다 더 길게 이어짐
                  (배수구 자체 철제 테두리를 연석으로 착각하지 않기 위함)
  4) 고른 직선을 실제 엣지 점에 다시 맞춤 (refine_line)
     Hough는 각도를 1° 단위로 투표하고, 선분 '끝점'만으로 fitLine을 하므로
     직선이 실제 연석 경계보다 살짝 기울 수 있다.
     → 직선 주변 띠 안의 Canny 엣지 '모든 점'을 모아 cv.fitLine(DIST_HUBER)로 다시 맞추고,
       띠 폭을 좁혀 가며 2~3번 반복한다.
"""
from dataclasses import dataclass, field
from typing import List, Optional

import cv2 as cv
import numpy as np


@dataclass
class CurbConfig:
    side: str = "right"          # 연석 위치: right | left | any
    search: float = 1.2          # 탐색 범위: 배수구 둘레로 긴 변의 몇 배까지
    min_len: float = 0.5         # 선분 최소 길이 (배수구 긴 변 대비)
    dist_ratio: float = 1.0      # 허용 거리 (배수구 긴 변 대비)
    max_angle: float = 25.0      # 허용 각도 차 (deg)
    extend: float = 0.15         # 배수구 끝보다 이만큼(긴 변 대비) 더 이어져야 연석으로 인정
    # --- refine (고른 직선을 엣지 점에 다시 맞추기) ---
    refine: bool = True
    refine_long_side: int = 1000                  # refine용 엣지는 긴 변을 이 크기로 줄인 영상에서 구함
    refine_bands: tuple = (0.2, 0.08, 0.03)       # 반복마다 띠 반폭 (배수구 긴 변 대비) → 점점 좁힘
    refine_min_band: float = 2.0                  # 띠 반폭 최소 픽셀 (축소 영상 기준)
    refine_grad_tol: float = 20.0                 # 엣지 기울기 방향이 직선 법선과 이 각도(deg) 이내인 점만 사용
    refine_min_seg: float = 0.04                  # 이보다 짧은(긴 변 대비) 엣지 조각은 버림
    refine_bins: int = 20                         # 점 분포 확인용 선분 구간 수
    refine_min_cover: float = 0.3                 # 엣지 점이 있는 구간 비율이 이보다 작으면 refine 포기
    refine_min_pts: int = 30                      # 점이 이보다 적으면 refine 포기 (원래 직선 유지)
    refine_max_turn: float = 8.0                  # 원래 직선보다 이만큼(deg) 넘게 돌아가면 엉뚱한 선 → 포기


@dataclass
class Line:
    p0: np.ndarray
    d: np.ndarray                # 단위 방향 벡터
    tmin: float
    tmax: float
    score: float                 # 묶인 선분 총 길이
    raw: Optional["Line"] = None          # refine 전 Hough 직선 (비교·시각화용)
    pts: Optional[np.ndarray] = None      # refine 마지막 반복에 쓰인 엣지 점 (N, 2)

    def endpoints(self):
        return self.p0 + self.tmin * self.d, self.p0 + self.tmax * self.d


@dataclass
class DrainCheck:
    ok: bool
    reason: str
    dist_ratio: float = float("nan")
    angle: float = float("nan")
    line_idx: int = -1


@dataclass
class CurbResult:
    lines: List[Line] = field(default_factory=list)       # 통과에 쓰인(또는 가장 가까웠던) 연석 직선
    checks: List[DrainCheck] = field(default_factory=list)


REASON_KO = {"on curb": "연석 확인", "no line": "주변에 직선 없음", "wrong side": "연석이 반대쪽",
             "far": "연석과 멂", "not parallel": "연석과 안 나란함", "short": "배수구 테두리일 뿐(연석 아님)"}


def _edges(img):
    gray = cv.GaussianBlur(cv.cvtColor(img, cv.COLOR_BGR2GRAY), (5, 5), 0)
    med = float(np.median(gray))                          # 밝기에 맞춘 자동 Canny 임계값 (밤 사진 대응)
    return cv.Canny(gray, int(max(0, 0.66 * med)), int(min(255, 1.33 * med)))


def _refine_edges(img, long_side: int):
    """refine 전용 엣지: 축소 영상의 Canny 엣지 + 엣지 방향.

    - 폰 사진(4032px) 원본 해상도에서는 콘크리트·화강암 입자 하나하나가 엣지가 되어,
      직선 주변 띠 안에 '질감 점'이 고르게 깔린다. 그러면 fitLine 결과가 띠 중심(=원래 직선)에 머문다.
    - cv.resize(INTER_AREA)로 줄이면 여러 픽셀을 평균 내므로 저역통과 필터처럼 작은 질감이 사라지고,
      연석처럼 크고 긴 밝기 경계만 남는다 (scale-space: 큰 구조는 작은 해상도에서 찾는다).
    - Sobel로 밝기 기울기(gx, gy)를 구하고 cv.phase로 방향 각도를 얻는다.
      기울기는 밝기가 가장 크게 바뀌는 방향 = 경계선에 '수직'인 방향이다.
    반환: (edges, grad_ang[deg], scale)  — 축소 좌표 = 원본 좌표 × scale
    """
    s = min(1.0, long_side / max(img.shape[:2]))
    small = cv.resize(img, None, fx=s, fy=s, interpolation=cv.INTER_AREA) if s < 1 else img
    gray = cv.GaussianBlur(cv.cvtColor(small, cv.COLOR_BGR2GRAY), (5, 5), 0)
    med = float(np.median(gray))
    edges = cv.Canny(gray, int(max(0, 0.66 * med)), int(min(255, 1.33 * med)))
    gx = cv.Sobel(gray, cv.CV_32F, 1, 0, ksize=3)
    gy = cv.Sobel(gray, cv.CV_32F, 0, 1, ksize=3)
    return edges, cv.phase(gx, gy, angleInDegrees=True), s


def _drain_quad(mask):
    """배수구 네 변 방향을 알기 위한 4꼭짓점 (approxPolyDP, 실패하면 minAreaRect)."""
    from .homography import corners_from_mask
    q, _ = corners_from_mask(mask)
    if q is None:
        cnts, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
        q = cv.boxPoints(cv.minAreaRect(np.vstack(cnts))).astype(np.float32)
    return q


def _group_segments(segs, ang_tol=5.0, rho_tol=8.0):
    """같은 직선 위 선분 묶기 → Line 리스트 (총 길이순)."""
    info = []
    for x1, y1, x2, y2 in segs:
        a = np.degrees(np.arctan2(y2 - y1, x2 - x1)) % 180
        t = np.radians(a)
        info.append((a, -np.sin(t) * x1 + np.cos(t) * y1, np.hypot(x2 - x1, y2 - y1)))
    used = np.zeros(len(segs), bool)
    lines = []
    for i in np.argsort([-L for *_, L in info]):
        if used[i]:
            continue
        ai, ri, _ = info[i]
        g = [j for j in range(len(segs)) if not used[j]
             and min(abs(ai - info[j][0]) % 180, 180 - abs(ai - info[j][0]) % 180) < ang_tol
             and (abs(ri - info[j][1]) < rho_tol or abs(ri + info[j][1]) < rho_tol)]
        used[g] = True
        pts = segs[g].reshape(-1, 2)
        vx, vy, x0, y0 = cv.fitLine(pts, cv.DIST_L2, 0, 0.01, 0.01).flatten()
        p0, d = np.array([x0, y0], np.float64), np.array([vx, vy], np.float64)
        t = (pts - p0) @ d
        lines.append(Line(p0, d, float(t.min()), float(t.max()), float(sum(info[k][2] for k in g))))
    lines.sort(key=lambda l: -l.score)
    return lines


def refine_line(ln: Line, redges, L: float, drain_mask, cfg: CurbConfig = CurbConfig()) -> Line:
    """Hough로 고른 직선을 실제 연석 경계의 엣지 점에 다시 맞춘다.

    원리
      - Hough 직선이 기우는 이유: (1) 각도를 1° 칸으로 양자화해서 투표하고, (2) 같은 직선으로 묶인
        선분들의 '끝점'만으로 fitLine 하므로, 연석 경계 + 근처 다른 선(도랑 이음매 등)의 끝점이
        섞이면 두 선의 중간 방향으로 기운다.
      - 현재 직선을 중심으로 폭 ±band 인 띠(cv.line을 굵게 그린 마스크) 안의 Canny 엣지 점을
        모두 모아(cv.findNonZero) 다시 직선을 맞추면, 경계 위의 수백 개 점이 직선을 결정한다.
      - cv.fitLine(DIST_HUBER): 최소제곱(L2)은 멀리 떨어진 점(낙엽·그림자 엣지)에 크게 끌려가지만,
        Huber 거리는 가까운 점에는 제곱, 먼 점에는 선형 비용을 줘서 이상치 영향을 줄인다
        (OpenCV 내부에서 가중치를 바꿔 가며 반복하는 IRLS 방식).
      - 띠를 넓게 → 좁게 반복 (coarse-to-fine): 처음엔 어긋난 경계가 띠 안에 들어오도록 넓게,
        다시 맞춘 직선을 중심으로 띠를 좁혀 연석 경계 점만 남긴다.
      - 엣지 방향 필터: 경계선 위 점의 밝기 기울기(Sobel)는 경계선에 수직이다.
        기울기 방향이 직선의 법선과 refine_grad_tol 이상 다르면 낙엽 테두리 등 다른 방향 엣지 → 제외.
      - 안전장치: 점이 너무 적거나, 직선의 한쪽 끝에만 몰려 있거나, 원래 직선에서 너무 많이 돌아가면
        엉뚱한 선에 붙은 것 → 그 단계 결과는 버리고 이전 직선 유지.
    redges: _refine_edges() 결과 (축소 영상 기준). 계산은 축소 좌표에서 하고 결과만 원본 좌표로 되돌린다.
    """
    edges, grad_ang, s = redges
    H, W = edges.shape
    # 배수구 격자 살 엣지는 제외 (Hough 단계와 같은 처리, 축소 좌표로 변환)
    dm = cv.resize(drain_mask, (W, H), interpolation=cv.INTER_NEAREST)
    keep = cv.bitwise_not(cv.dilate(dm, np.ones((5, 5), np.uint8)))
    edges = cv.bitwise_and(edges, keep)

    # 원본 좌표 직선 → 축소 좌표 직선 (방향 벡터는 그대로, 위치·길이만 s배)
    p0, d, tmin, tmax = ln.p0 * s, ln.d.copy(), ln.tmin * s, ln.tmax * s
    used = None
    for band_ratio in cfg.refine_bands:
        band = max(cfg.refine_min_band, band_ratio * L * s)
        # 1) 띠 마스크: 현재 선분을 두께 2*band로 그림 (길이 방향 범위도 tmin~tmax로 제한)
        a, b = p0 + tmin * d, p0 + tmax * d
        band_mask = np.zeros((H, W), np.uint8)
        cv.line(band_mask, tuple(np.round(a).astype(int)), tuple(np.round(b).astype(int)), 255,
                thickness=int(round(2 * band)) + 1)
        # 2) 띠 안의 Canny 엣지
        cand = cv.bitwise_and(edges, band_mask)
        # 3) 엣지 방향 필터: 법선 n = d를 90° 돌린 벡터. 경계 양쪽 밝기 순서는 상관없게 180° 주기로 비교
        n_ang = np.degrees(np.arctan2(d[0], -d[1]))
        diff = np.abs((grad_ang - n_ang + 90.0) % 180.0 - 90.0)
        cand[diff > cfg.refine_grad_tol] = 0
        # 4) 연결 성분 길이 필터: 방향이 맞아도 낙엽 결·바닥 입자는 짧은 조각이다.
        #    connectedComponentsWithStats로 이어진 엣지 덩어리마다 픽셀 수를 세어 짧은 조각을 버린다.
        n, lab, stats, _ = cv.connectedComponentsWithStats(cand, connectivity=8)
        min_px = max(5, cfg.refine_min_seg * L * s)
        long_ids = np.where(stats[1:, cv.CC_STAT_AREA] >= min_px)[0] + 1
        pts = cv.findNonZero(np.isin(lab, long_ids).astype(np.uint8))
        if pts is None or len(pts) < cfg.refine_min_pts:
            break
        pts = pts.reshape(-1, 2)
        # 4') 분포 확인: 점이 직선 한쪽 끝에만 몰려 있으면(예: 낙엽 몇 장) 기울기를 믿을 수 없다.
        #     선분을 refine_bins 칸으로 나눠 점이 있는 칸의 비율이 refine_min_cover 미만이면 중단.
        t = (pts - p0) @ d
        hist, _ = np.histogram(t, bins=cfg.refine_bins, range=(tmin, tmax))
        if np.count_nonzero(hist) < cfg.refine_min_cover * cfg.refine_bins:
            break
        # 5) Huber 거리로 직선 맞추기 → (vx, vy) 단위 방향, (x0, y0) 직선 위 한 점
        vx, vy, x0, y0 = cv.fitLine(pts.astype(np.float32), cv.DIST_HUBER, 0, 0.01, 0.01).flatten()
        nd = np.array([vx, vy], np.float64)
        if nd @ ln.d < 0:                                   # 방향 부호를 원래 직선과 맞춤
            nd = -nd
        # 6) 안전장치: 원래 Hough 직선에서 너무 많이 돌아가면 다른 선에 끌려간 것
        if np.degrees(np.arccos(np.clip(nd @ ln.d, -1, 1))) > cfg.refine_max_turn:
            break
        # 7) 길이 범위: 이전 선분 양 끝을 새 직선에 수직 투영 (연석이 이어지는 범위는 Hough 결과를 신뢰)
        np0 = np.array([x0, y0], np.float64)
        ta, tb = (np.array([a, b]) - np0) @ nd
        p0, d, tmin, tmax = np0, nd, float(min(ta, tb)), float(max(ta, tb))
        used = pts
    if used is None:
        return ln
    # 축소 좌표 → 원본 좌표
    return Line(p0 / s, d, tmin / s, tmax / s, ln.score, raw=ln, pts=(used / s).astype(np.int32))


def check_drain(img_edges, drain_mask, cfg: CurbConfig = CurbConfig()):
    """배수구 하나에 대해 오른쪽 연석 직선을 찾고 통과 여부 판단 → (DrainCheck, Line or None)"""
    H, W = drain_mask.shape
    q = _drain_quad(drain_mask)
    c = q.mean(axis=0).astype(np.float64)
    sides = [q[(i + 1) % 4] - q[i] for i in range(4)]
    L = max(np.linalg.norm(s) for s in sides)
    side_ang = [np.degrees(np.arctan2(s[1], s[0])) % 180 for s in sides]

    # ROI: 배수구 bounding box를 search×L 만큼 확장
    x, y, w, h = cv.boundingRect(q.astype(np.int32))
    m = int(cfg.search * L)
    x0, y0, x1, y1 = max(0, x - m), max(0, y - m), min(W, x + w + m), min(H, y + h + m)
    roi = img_edges[y0:y1, x0:x1].copy()
    # 격자 살 엣지 제거 (배수구 마스크 + 약간 바깥)
    roi[cv.dilate(drain_mask, np.ones((7, 7), np.uint8))[y0:y1, x0:x1] > 0] = 0

    segs = cv.HoughLinesP(roi, 1, np.pi / 180, threshold=30,
                          minLineLength=max(15, cfg.min_len * L * 0.5), maxLineGap=0.15 * L)
    if segs is None:
        return DrainCheck(False, "no line"), None
    segs = segs.reshape(-1, 4).astype(np.float32) + [x0, y0, x0, y0]
    b = 4   # 사진 테두리에 붙은 선분 제거 (사진 경계는 연석이 아님)
    on_border = (((segs[:, 0] < b) & (segs[:, 2] < b)) | ((segs[:, 0] > W - b) & (segs[:, 2] > W - b)) |
                 ((segs[:, 1] < b) & (segs[:, 3] < b)) | ((segs[:, 1] > H - b) & (segs[:, 3] > H - b)))
    segs = segs[~on_border]
    if len(segs) == 0:
        return DrainCheck(False, "no line"), None
    lines = [ln for ln in _group_segments(segs) if ln.score >= cfg.min_len * L]
    if not lines:
        return DrainCheck(False, "no line"), None

    best, best_ln, best_rank = None, None, None
    for k, ln in enumerate(lines):
        v = c - ln.p0
        t_c = v @ ln.d
        foot = ln.p0 + t_c * ln.d                         # 배수구 중심에서 직선에 내린 수선의 발
        to_line = foot - c
        dist = float(np.linalg.norm(to_line))
        # 오른쪽 판정: 수선 방향의 x성분이 양수 (거의 수평인 연석은 위·아래라 x성분≈0 → 허용)
        if cfg.side == "right":
            side_ok = to_line[0] >= -0.15 * L
        elif cfg.side == "left":
            side_ok = to_line[0] <= 0.15 * L
        else:
            side_ok = True
        line_ang = np.degrees(np.arctan2(ln.d[1], ln.d[0])) % 180
        dang = min(min(abs(line_ang - a) % 180, 180 - abs(line_ang - a) % 180) for a in side_ang)
        # 배수구를 직선 방향으로 투영한 범위보다 직선이 더 이어지는가
        tq = (q - ln.p0) @ ln.d
        ext = max(tq.min() - ln.tmin, ln.tmax - tq.max())
        conds = [("wrong side", side_ok), ("far", dist <= cfg.dist_ratio * L),
                 ("not parallel", dang <= cfg.max_angle), ("short", ext >= cfg.extend * L)]
        failed = [r for r, ok in conds if not ok]
        chk = DrainCheck(not failed, failed[0] if failed else "on curb", dist / L, float(dang), k)
        rank = (len(failed) == 0, -len(failed), ln.score)   # 통과 > 덜 실패 > 긴 직선
        if best is None or rank > best_rank:
            best, best_ln, best_rank = chk, ln, rank
    return best, best_ln


def apply_curb_constraint(img, drains, leaf_mask=None, cfg: CurbConfig = CurbConfig()) -> CurbResult:
    edges = _edges(img)
    redges = _refine_edges(img, cfg.refine_long_side) if cfg.refine else None
    res = CurbResult()
    for d in drains:
        chk, ln = check_drain(edges, d, cfg)
        # 통과 여부는 Hough 직선으로 판단하고(검출 실험 결과 유지), 표시·이후 단계에 쓰는 직선만 정밀화
        if ln is not None and cfg.refine:
            q = _drain_quad(d)
            L = max(np.linalg.norm(q[(i + 1) % 4] - q[i]) for i in range(4))
            ln = refine_line(ln, redges, L, d, cfg)
        if ln is not None:
            res.lines.append(ln)
            chk.line_idx = len(res.lines) - 1
        res.checks.append(chk)
    return res
