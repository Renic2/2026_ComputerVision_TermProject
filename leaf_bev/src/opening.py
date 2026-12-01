"""
③④⑤ 낙엽 마스크 보정 → BEV에서 개구율 계산 → 상태 판정

개구율(%) = 낙엽에 덮이지 않은 격자 면적 ÷ 전체 격자 면적 × 100
  * BEV(위에서 본 영상)에서는 격자의 모든 부분이 같은 크기로 펴지므로
    픽셀 수 비율 = 실제 면적 비율 이 된다.
  * 원본 영상에서 바로 세면 가까운 쪽은 크게, 먼 쪽은 작게 찍혀서
    낙엽이 어디 있느냐에 따라 값이 왜곡된다 → baseline으로 같이 계산해서 비교.
"""
from dataclasses import dataclass
from typing import Optional, Tuple

import cv2 as cv
import numpy as np

from .detector import hsv_leaf_mask
from .homography import bev_size, compute_homography, corners_from_mask, make_landscape, warp

REFINE_MODES = ("yolo", "hsv", "union", "intersect")


@dataclass
class Config:
    grid_rows: int = 4            # 격자를 rows x cols 칸으로 나눠 칸별 피복률 계산
    grid_cols: int = 8
    bev_long_side: int = 600      # BEV 이미지 긴 변 픽셀
    aspect: Optional[float] = None  # 격자 실제 가로/세로 비 (모르면 None → 이미지에서 추정)
    margin: float = 0.02          # 격자 바깥 테두리(프레임) 제외 비율
    refine: str = "yolo"          # 낙엽 마스크: yolo | hsv | union | intersect
    cell_dirty_thr: float = 0.5   # 칸 피복률이 이 값 이상이면 '청소 필요 칸'
    th_normal: float = 70.0       # 개구율 >= 70%  → 정상
    th_priority: float = 40.0     # 개구율 <  40%  → 우선 청소 (그 사이는 청소 권장)
    fill_leaf: bool = True        # 꼭짓점 찾을 때 배수구에 붙은 낙엽도 격자 영역으로 간주


@dataclass
class Result:
    corners: np.ndarray
    corner_method: str
    H: np.ndarray
    bev_size: Tuple[int, int]
    bev_img: np.ndarray
    bev_leaf: np.ndarray
    valid: np.ndarray              # BEV에서 계산에 쓰인 격자 영역
    leaf_mask: np.ndarray          # 보정된 낙엽 마스크 (원본 좌표계)
    open_ratio: float              # 제안 방법: BEV 기준 개구율 (%)
    open_ratio_baseline: float     # 비교용: 원본 픽셀 기준 개구율 (%)
    cell_cover: np.ndarray         # (rows, cols) 칸별 피복률 0~1
    dirty_cells: int
    status: str                    # 'normal' | 'recommend' | 'priority'


def refine_leaf_mask(img, leaf_yolo, region, mode: str) -> np.ndarray:
    """YOLO 낙엽 마스크를 HSV 색 정보로 보정.

    - yolo      : YOLO 그대로
    - hsv       : 색만 사용 (모델 없을 때)
    - union     : YOLO가 놓친 낙엽을 색으로 추가 (Recall↑)
    - intersect : YOLO 마스크가 뭉툭하게 퍼진 부분을 색으로 깎음 (Precision↑)
    region: 격자 주변 영역 – 격자 밖 낙엽색 물체가 영향을 주지 않게 제한
    """
    if leaf_yolo is None:
        leaf_yolo = np.zeros(img.shape[:2], np.uint8)
    if mode == "yolo":
        return leaf_yolo
    hsv = hsv_leaf_mask(img) & region
    if mode == "hsv":
        return hsv
    if mode == "union":
        m = leaf_yolo | hsv
    elif mode == "intersect":
        m = leaf_yolo & cv.dilate(hsv, np.ones((3, 3), np.uint8))
    else:
        raise ValueError(mode)
    return cv.morphologyEx(m, cv.MORPH_CLOSE, cv.getStructuringElement(cv.MORPH_ELLIPSE, (5, 5)))


def extend_drain_with_leaves(drain, leaf, gap: int = 15):
    """낙엽이 격자 가장자리를 덮으면 YOLO 배수구 마스크가 그만큼 줄어들어 꼭짓점이 안쪽으로 밀린다.
    배수구 마스크에 닿아 있는(gap 픽셀 이내) 낙엽 덩어리를 배수구 영역에 합쳐서 격자 외곽을 복원한다.
    한계: 격자 밖으로 크게 삐져나온 낙엽이 있으면 격자가 실제보다 크게 잡힐 수 있음 → m 키로 수동 보정."""
    if leaf is None or not leaf.any():
        return drain
    n, lab = cv.connectedComponents(leaf)
    near = cv.dilate(drain, np.ones((gap, gap), np.uint8))
    ids = np.unique(lab[(near > 0) & (leaf > 0)])
    ids = ids[ids > 0]
    return drain | (np.isin(lab, ids).astype(np.uint8) * 255)


def classify(open_ratio: float, cfg: Config) -> str:
    if open_ratio >= cfg.th_normal:
        return "normal"
    if open_ratio >= cfg.th_priority:
        return "recommend"
    return "priority"


def analyze(img: np.ndarray, drain_mask: Optional[np.ndarray], leaf_yolo: Optional[np.ndarray],
            cfg: Config, corners: Optional[np.ndarray] = None) -> Optional[Result]:
    # ② 격자 꼭짓점 (수동 클릭이 있으면 우선)
    method = "manual"
    if corners is None:
        if drain_mask is None:
            return None
        m = extend_drain_with_leaves(drain_mask, leaf_yolo) if cfg.fill_leaf else drain_mask
        corners, method = corners_from_mask(m)
        if corners is None:
            return None
        if cfg.fill_leaf:
            method += "+leaf"

    if cfg.aspect is None:          # 실제 비율을 모르면 BEV를 가로로 통일
        corners = make_landscape(corners)

    # 격자 다각형 (원본 좌표) — baseline 계산과 HSV 보정 범위 제한에 사용
    poly = np.zeros(img.shape[:2], np.uint8)
    cv.fillPoly(poly, [corners.astype(np.int32)], 255)
    region = cv.dilate(poly, np.ones((15, 15), np.uint8))

    # ③ 낙엽 마스크 보정
    leaf = refine_leaf_mask(img, leaf_yolo, region, cfg.refine)

    # ② Homography → BEV
    size = bev_size(corners, cfg.bev_long_side, cfg.aspect)
    H = compute_homography(corners, size)
    if H is None:          # 꼭짓점이 한 직선 위에 있는 등 퇴화된 경우
        return None
    bev_img = warp(img, H, size)
    bev_leaf = warp(leaf, H, size, is_mask=True)

    w, h = size
    mx, my = int(w * cfg.margin), int(h * cfg.margin)
    valid = np.zeros((h, w), np.uint8)
    valid[my:h - my, mx:w - mx] = 255
    bev_leaf &= valid

    # ④ 개구율 (BEV, 제안 방법)
    area = cv.countNonZero(valid)
    covered = cv.countNonZero(bev_leaf)
    open_ratio = 100.0 * (1 - covered / max(area, 1))

    # ④' 개구율 (원본 픽셀, baseline) — 같은 격자 다각형을 쓰므로 차이는 '원근 보정' 효과만 반영
    p_area = cv.countNonZero(poly)
    p_cov = cv.countNonZero(leaf & poly)
    open_ratio_base = 100.0 * (1 - p_cov / max(p_area, 1))

    # 칸별 피복률
    R, C = cfg.grid_rows, cfg.grid_cols
    cell = np.zeros((R, C), np.float32)
    ys = np.linspace(my, h - my, R + 1).astype(int)
    xs = np.linspace(mx, w - mx, C + 1).astype(int)
    for i in range(R):
        for j in range(C):
            roi = bev_leaf[ys[i]:ys[i + 1], xs[j]:xs[j + 1]]
            cell[i, j] = cv.countNonZero(roi) / max(roi.size, 1)
    dirty = int((cell >= cfg.cell_dirty_thr).sum())

    # ⑤ 상태 판정
    return Result(corners, method, H, size, bev_img, bev_leaf, valid, leaf,
                  open_ratio, open_ratio_base, cell, dirty, classify(open_ratio, cfg))
