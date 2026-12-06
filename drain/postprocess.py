"""후처리: 사각형 피팅, 개구율, truncated, 신뢰도, 등급 (docs/SPEC.md 4절).

입력은 leaf_bev 의 Detection (drain/detect.py 참고). 마스크는 0/255 uint8이든 bool이든 받는다.
"""
import cv2
import numpy as np

from . import config as C
from .rectify import quad_corners, rectified_open_ratio
from .schema import DrainResult

Corners = list[tuple[float, float]]


def _as_bool(mask: np.ndarray) -> np.ndarray:
    return np.asarray(mask) > 0


def order_corners(pts) -> Corners:
    """4점을 좌하 → 우하 → 우상 → 좌상 순서로 정렬 (이미지 좌표, 원점 좌상단, y 아래로 증가).

    무게중심 기준 각도로 화면상 반시계 방향(좌하→우하→우상→좌상)으로 정렬한 뒤,
    y - x 가 가장 큰 점(가장 왼쪽 아래)을 시작점으로 돌린다.
    정확히 45° 기운 사각형은 '좌하'가 두 점 중 어느 쪽인지 원래 모호하다 (SPEC 11절 확인 필요 항목).
    """
    p = np.asarray(pts, np.float64).reshape(4, 2)
    c = p.mean(axis=0)
    ang = np.arctan2(p[:, 1] - c[1], p[:, 0] - c[0])   # y 아래 좌표계: 각도 감소 = 화면상 반시계
    p = p[np.argsort(-ang)]
    p = np.roll(p, -int(np.argmax(p[:, 1] - p[:, 0])), axis=0)
    return [(float(x), float(y)) for x, y in p]


def fit_rectangle(mask: np.ndarray) -> Corners:
    """cv2.minAreaRect로 마스크(조각 포함 전체 픽셀)를 감싸는 회전 사각형의 코너 4점."""
    pts = cv2.findNonZero(_as_bool(mask).astype(np.uint8))
    if pts is None:
        raise ValueError("빈 마스크")
    return order_corners(cv2.boxPoints(cv2.minAreaRect(pts)))


def open_ratio(drain_mask: np.ndarray, leaf_mask: np.ndarray | None) -> float:
    """개구율 = 1 - |leaf ∩ drain| / |drain|"""
    d = _as_bool(drain_mask)
    area = int(d.sum())
    if area == 0:
        raise ValueError("빈 drain 마스크")
    if leaf_mask is None:
        return 1.0
    covered = int((d & _as_bool(leaf_mask)).sum())
    return 1.0 - covered / area


def is_truncated(mask: np.ndarray, margin: int = C.TRUNCATED_MARGIN_PX) -> bool:
    """drain 마스크가 이미지 경계에서 margin 픽셀 이내(경계 띠 폭 margin)에 닿으면 True."""
    m = _as_bool(mask)
    return bool(m[:margin].any() or m[-margin:].any() or m[:, :margin].any() or m[:, -margin:].any())


def _rect_mask(shape, corners: Corners) -> np.ndarray:
    r = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(r, [np.round(np.asarray(corners)).astype(np.int32)], 1)
    return r > 0


def fit_score(mask: np.ndarray, corners: Corners) -> float:
    """사각형 피팅 점수 = |mask ∩ rect| / |mask ∪ rect|"""
    m = _as_bool(mask)
    r = _rect_mask(m.shape, corners)
    union = int((m | r).sum())
    return int((m & r).sum()) / union if union else 0.0


def aspect_ratio(corners: Corners) -> float:
    """긴 변 / 짧은 변 (이웃한 두 변 기준)."""
    p = np.asarray(corners)
    a = float(np.linalg.norm(p[1] - p[0]))
    b = float(np.linalg.norm(p[2] - p[1]))
    short = min(a, b)
    return max(a, b) / short if short > 0 else float("inf")


def confidence(model_conf: float, fit: float, aspect: float, truncated: bool) -> float:
    """SPEC 4-4: 가중 평균 (가중치는 config.py)."""
    aspect_ok = 1.0 if C.ASPECT_MIN <= aspect <= C.ASPECT_MAX else 0.0
    parts = [(C.W_MODEL, model_conf), (C.W_FIT, fit), (C.W_ASPECT, aspect_ok),
             (C.W_TRUNC, 0.0 if truncated else 1.0)]
    wsum = sum(w for w, _ in parts)
    return float(np.clip(sum(w * v for w, v in parts) / wsum, 0.0, 1.0))


def grade(open_ratio_value: float | None, conf: float) -> str:
    """SPEC 4-5. 개구율을 계산할 수 없는 경우(truncated)도 "Uncertain"."""
    if conf < C.CONF_UNCERTAIN or open_ratio_value is None:
        return "Uncertain"
    if open_ratio_value >= C.GRADE_OPEN:
        return "Open"
    if open_ratio_value >= C.GRADE_CLOSED:
        return "Semi-Closed"
    return "Closed"


def analyze_drain(drain_id: int, drain_mask: np.ndarray, leaf_mask: np.ndarray | None,
                  model_conf: float, rectify: bool = True) -> DrainResult:
    """drain 하나 → DrainResult"""
    m = _as_bool(drain_mask)
    corners = fit_rectangle(m)
    trunc = is_truncated(m)
    leaf = _as_bool(leaf_mask) if leaf_mask is not None else np.zeros_like(m)
    ratio = None if trunc else open_ratio(m, leaf)
    ratio_rect = None
    if rectify and not trunc:
        # 정면화는 실제 사각형 꼭짓점으로 (minAreaRect 코너는 원근 보정이 안 됨, rectify.py 참고)
        quad, _ = quad_corners(m)
        ratio_rect = rectified_open_ratio(m, leaf, quad if quad is not None else corners)
    conf = confidence(model_conf, fit_score(m, corners), aspect_ratio(corners), trunc)
    return DrainResult(drain_id=drain_id, open_ratio=ratio, open_ratio_rectified=ratio_rect,
                       corners=corners, mask=m, confidence=conf, grade=grade(ratio, conf),
                       truncated=trunc)


def postprocess(detection, rectify: bool = True) -> list[DrainResult]:
    """leaf_bev Detection → DrainResult 목록. 빈 drain 마스크는 건너뛴다.

    drain_id 는 Detection.drains 의 인덱스 (leaf_bev가 모델 confidence 높은 순으로 정렬해 둠).
    """
    results = []
    for i, (mask, conf) in enumerate(zip(detection.drains, detection.drain_confs)):
        if not _as_bool(mask).any():
            continue
        results.append(analyze_drain(i, mask, detection.leaf_mask, float(conf), rectify))
    return results
