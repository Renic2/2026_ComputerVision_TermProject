"""
② Homography 단계 (L05 Planar Homography, perspective_correction.py 응용)

배수구 격자는 '평면'이므로, 이미지 속 격자 네 꼭짓점 x_i 와
위에서 본 직사각형의 네 꼭짓점 x_i' 사이에 x_i' = H x_i 를 만족하는 H(3x3, 8 DOF)가 존재한다.
4점 이상의 대응점 → cv.findHomography → cv.warpPerspective 로 위에서 본 영상(BEV)을 만든다.
"""
from typing import Optional, Tuple

import cv2 as cv
import numpy as np


def order_corners(pts: np.ndarray) -> np.ndarray:
    """4점을 [좌상, 우상, 우하, 좌하] (화면 기준 시계방향) 순서로 정렬.

    x+y 최소/최대로 고르는 흔한 방법은 격자가 45° 가까이 기울면 같은 점이 두 번 뽑혀 깨진다.
    → 무게중심 기준 각도로 시계방향 정렬한 뒤, x+y가 가장 작은 점을 시작점(좌상)으로 돌린다.
    """
    pts = np.asarray(pts, np.float32).reshape(4, 2)
    c = pts.mean(axis=0)
    ang = np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0])   # 이미지 좌표(y 아래)에서 증가 = 시계방향
    pts = pts[np.argsort(ang)]
    return np.roll(pts, -int(np.argmin(pts.sum(axis=1))), axis=0)


def make_landscape(corners: np.ndarray) -> np.ndarray:
    """BEV가 항상 가로로 길게 나오도록, 좌상→우상 변이 긴 변이 되게 시작점을 한 칸 돌린다.
    (칸 나누기 4x8이 '긴 변 8칸' 기준이므로 방향을 통일)"""
    tl, tr, br, bl = corners
    horiz = np.linalg.norm(tr - tl) + np.linalg.norm(br - bl)
    vert = np.linalg.norm(bl - tl) + np.linalg.norm(br - tr)
    return np.roll(corners, -1, axis=0) if vert > horiz * 1.05 else corners


def corners_from_mask(mask: np.ndarray) -> Tuple[Optional[np.ndarray], str]:
    """YOLO 배수구 마스크 → 격자 4꼭짓점.

    1) findContours로 외곽선 추출 — 낙엽이 격자를 덮으면 YOLO 배수구 마스크가
       여러 조각으로 쪼개지므로, 큰 조각 하나가 아니라 '모든 조각'을 모은다
    2) convexHull(볼록 껍질)로 낙엽에 파먹힌 오목한 부분/조각 사이 빈틈을 메움
    3) approxPolyDP의 epsilon을 키워가며 꼭짓점이 정확히 4개가 되는 지점을 찾음
    4) 4각형이 이상하면(면적이 hull보다 훨씬 작음 등) minAreaRect(회전된 최소 사각형)로 대체
    """
    contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    contours = [c for c in contours if cv.contourArea(c) >= 50]   # 점 잡음 제거
    if not contours:
        return None, "fail"
    pts = np.vstack(contours)
    hull = cv.convexHull(pts)
    hull_area = cv.contourArea(hull)
    if hull_area < 400:
        return None, "fail"
    peri = cv.arcLength(hull, True)
    for eps in np.linspace(0.01, 0.10, 19):
        approx = cv.approxPolyDP(hull, eps * peri, True)
        if len(approx) == 4:
            quad = order_corners(approx)
            if cv.isContourConvex(quad.astype(np.int32)) and cv.contourArea(quad) > 0.8 * hull_area:
                return quad, "approxPolyDP"
            break
        if len(approx) < 4:
            break
    box = cv.boxPoints(cv.minAreaRect(hull))
    return order_corners(box), "minAreaRect"


def bev_size(corners: np.ndarray, long_side: int = 600,
             aspect: Optional[float] = None) -> Tuple[int, int]:
    """BEV 출력 크기 (w, h).

    aspect(가로/세로)를 알면(예: 실측 격자 500x400mm → 1.25) 그대로 사용.
    모르면 마주보는 변 중 긴 쪽 길이 비율로 근사 (원근 때문에 먼 변이 짧아지므로 긴 변을 사용).
    """
    if aspect is None:
        tl, tr, br, bl = corners
        w = max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))
        h = max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))
        aspect = w / max(h, 1e-6)
        aspect = float(np.clip(aspect, 0.25, 4.0))   # 원근으로 한 변이 심하게 짧게 찍혀도 과도한 비율 방지
    if aspect >= 1:
        return long_side, max(int(round(long_side / aspect)), 1)
    return max(int(round(long_side * aspect)), 1), long_side


def compute_homography(corners: np.ndarray, size: Tuple[int, int]) -> np.ndarray:
    w, h = size
    dst = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], np.float32)
    H, _ = cv.findHomography(corners.astype(np.float32), dst)
    return H


def warp(img: np.ndarray, H: np.ndarray, size: Tuple[int, int], is_mask: bool = False) -> np.ndarray:
    # 마스크는 0/255 값이 섞이지 않도록 최근접 보간
    interp = cv.INTER_NEAREST if is_mask else cv.INTER_LINEAR
    return cv.warpPerspective(img, H, size, flags=interp)


def pick_corners_manually(img: np.ndarray, win: str = "Click 4 grate corners") -> Optional[np.ndarray]:
    """수업 perspective_correction.py처럼 마우스로 4점 클릭. r=다시, ESC=취소."""
    pts = []

    def on_mouse(event, x, y, flags, param):
        if event == cv.EVENT_LBUTTONDOWN and len(pts) < 4:
            pts.append((x / scale, y / scale))

    scale = min(1.0, 1200 / max(img.shape[:2]))
    view = cv.resize(img, None, fx=scale, fy=scale)
    cv.namedWindow(win)
    cv.setMouseCallback(win, on_mouse)
    while True:
        disp = view.copy()
        cv.putText(disp, "Click 4 corners of the grate (any order) | r: reset | ESC: cancel",
                   (10, 25), cv.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
        for i, (x, y) in enumerate(pts):
            p = (int(x * scale), int(y * scale))
            cv.circle(disp, p, 6, (0, 255, 0), -1)
            cv.putText(disp, str(i + 1), (p[0] + 8, p[1] - 8), cv.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
        if len(pts) >= 2:
            cv.polylines(disp, [(np.array(pts) * scale).astype(np.int32)], len(pts) == 4, (0, 255, 0), 2)
        cv.imshow(win, disp)
        key = cv.waitKey(20) & 0xFF
        if len(pts) == 4:
            cv.waitKey(300)
            break
        if key == ord('r'):
            pts.clear()
        elif key == 27:
            cv.destroyWindow(win)
            return None
    cv.destroyWindow(win)
    return order_corners(np.array(pts))
