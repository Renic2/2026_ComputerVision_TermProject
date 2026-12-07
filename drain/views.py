"""지도 정보창에서 보여 줄 이미지 2종 (원본 사진은 저장하지 않는다).

  photo : 배수구 주변만 자른 사진
  bev   : 위에서 본 격자 + 칸별 낙엽 덮임 (빨간 칸 = 청소 필요).
          leaf_bev/src/visualize.py render() 두 번째 패널과 같은 그림을 제목 줄 없이 그린다.

leaf_bev 폴더는 수정하지 않고 가져다 쓴다.
"""
import cv2
import numpy as np

from . import detect  # noqa: F401  (leaf_bev 경로 등록)
from src.opening import Config, analyze  # noqa: E402  (leaf_bev/src)
from src.visualize import _overlay  # noqa: E402

# 정보창 표시 폭이 최대 320px이라 480px이면 고해상도 폰에서도 충분하다.
# 640px·품질 85 → 480px·품질 75 로 파일 크기 약 1/2 (테스트 사진 평균 110KB → 49KB)
LONG_SIDE = 480          # 저장 이미지 긴 변
PAD = 0.25               # 자르기 여백 (배수구 bbox 대비)
JPEG_QUALITY = 75
LEAF_BGR = (0, 140, 255)     # visualize.py 와 같은 낙엽 색 (주황)


def crop_box(mask: np.ndarray, shape, pad: float = PAD):
    """마스크 bbox에 여백을 붙인 (y0, y1, x0, x1). 마스크가 비어 있으면 None."""
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    px, py = int((x1 - x0) * pad), int((y1 - y0) * pad)
    h, w = shape[:2]
    return max(0, y0 - py), min(h, y1 + py + 1), max(0, x0 - px), min(w, x1 + px + 1)


def to_jpeg(img: np.ndarray, long_side: int | None = None) -> bytes | None:
    s = min(1.0, (long_side or LONG_SIDE) / max(img.shape[:2]))
    if s < 1:
        size = (max(1, int(img.shape[1] * s)), max(1, int(img.shape[0] * s)))
        img = cv2.resize(img, size, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    return buf.tobytes() if ok else None


def photo_image(img: np.ndarray, drain_mask: np.ndarray) -> bytes | None:
    box = crop_box(drain_mask, img.shape)
    if box is None:
        return None
    y0, y1, x0, x1 = box
    return to_jpeg(img[y0:y1, x0:x1])


def bev_image(img: np.ndarray, drain_mask: np.ndarray, leaf_mask: np.ndarray | None) -> bytes | None:
    """격자 꼭짓점을 못 찾으면 None."""
    cfg = Config()
    res = analyze(img, drain_mask, leaf_mask, cfg)
    if res is None:
        return None
    # ↓ visualize.render() '패널 2'와 같은 그리기 (제목 줄만 뺌)
    w, h = res.bev_size
    out = _overlay(res.bev_img, res.bev_leaf, LEAF_BGR, 0.45)
    mx, my = int(w * cfg.margin), int(h * cfg.margin)
    ys = np.linspace(my, h - my, cfg.grid_rows + 1).astype(int)
    xs = np.linspace(mx, w - mx, cfg.grid_cols + 1).astype(int)
    for i in range(cfg.grid_rows):
        for j in range(cfg.grid_cols):
            dirty = res.cell_cover[i, j] >= cfg.cell_dirty_thr
            cv2.rectangle(out, (xs[j], ys[i]), (xs[j + 1] - 1, ys[i + 1] - 1),
                          (0, 0, 255) if dirty else (255, 255, 255), 3 if dirty else 1)
    return to_jpeg(out)


def make_views(img: np.ndarray, drain_mask: np.ndarray, leaf_mask: np.ndarray | None) -> dict[str, bytes]:
    """{'photo': ..., 'bev': ...} 중 만들어진 것만."""
    out = {"photo": photo_image(img, drain_mask), "bev": bev_image(img, drain_mask, leaf_mask)}
    return {k: v for k, v in out.items() if v}
