"""코너 4점으로 homography → 정면 뷰에서 개구율 재계산 (SPEC 4절, 텀프 전용 호출).

주의: SPEC의 fit_rectangle(minAreaRect) 코너는 항상 직사각형이라, 그것으로 정면화하면
회전만 될 뿐 원근 보정이 되지 않는다. 그래서 정면화에는 quad_corners()로 구한
'실제 사각형(사다리꼴)' 꼭짓점을 쓰고, DrainResult.corners 는 SPEC대로 minAreaRect를 유지한다.
"""
import cv2
import numpy as np

from .detect import LEAF_BEV_DIR  # noqa: F401  (leaf_bev/src 를 import 경로에 올림)
from src.homography import corners_from_mask  # noqa: E402  (leaf_bev/src/homography.py)


def quad_corners(drain_mask: np.ndarray) -> tuple[list[tuple[float, float]] | None, str]:
    """drain 마스크 → 실제 사각형 꼭짓점 4점 (좌하→우하→우상→좌상), 방법 이름.

    leaf_bev의 corners_from_mask 사용: 모든 조각 convexHull → approxPolyDP로 4점,
    실패하면 minAreaRect. 그것도 실패하면 (None, "fail").
    """
    from .postprocess import order_corners

    m = (np.asarray(drain_mask) > 0).astype(np.uint8) * 255
    q, method = corners_from_mask(m)
    if q is None:
        return None, method
    return order_corners(q), method


def _side(a, b) -> float:
    return float(np.hypot(b[0] - a[0], b[1] - a[1]))


def rectify_masks(drain_mask: np.ndarray, leaf_mask: np.ndarray,
                  corners: list[tuple[float, float]]) -> tuple[np.ndarray, np.ndarray] | None:
    """corners(좌하→우하→우상→좌상)를 정면 직사각형으로 펴서 (drain, leaf) bool 마스크를 반환.

    출력 크기는 마주 보는 변 중 긴 쪽 길이를 그대로 사용한다 (별도 해상도 상수 없음).
    퇴화된 사각형이면 None.
    """
    bl, br, tr, tl = corners
    w = int(round(max(_side(bl, br), _side(tl, tr))))
    h = int(round(max(_side(bl, tl), _side(br, tr))))
    if w < 2 or h < 2:
        return None
    src = np.float32([bl, br, tr, tl])
    dst = np.float32([[0, h - 1], [w - 1, h - 1], [w - 1, 0], [0, 0]])
    H = cv2.getPerspectiveTransform(src, dst)

    def warp(m):
        return cv2.warpPerspective(np.asarray(m, bool).astype(np.uint8), H, (w, h),
                                   flags=cv2.INTER_NEAREST) > 0

    return warp(drain_mask), warp(leaf_mask)


def rectified_open_ratio(drain_mask: np.ndarray, leaf_mask: np.ndarray,
                         corners: list[tuple[float, float]]) -> float | None:
    """정면 뷰에서 open_ratio = 1 - |leaf ∩ drain| / |drain|."""
    from .postprocess import open_ratio

    out = rectify_masks(drain_mask, leaf_mask, corners)
    if out is None:
        return None
    d, l = out
    if not d.any():
        return None
    return open_ratio(d, l)
