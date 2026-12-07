"""지도 정보창에서 보여 줄 이미지 3종 (원본 사진은 저장하지 않는다).

  photo : 배수구 주변만 자른 사진 (기존 썸네일)
  seg   : YOLO-Seg 결과 (배수구·낙엽 마스크 + 신뢰도) — photo와 같은 영역만 잘라 낸다
  bev   : leaf_bev/src/visualize.py render() 의 두 번째 패널 (위에서 본 격자, 빨간 칸=청소 필요)

leaf_bev 폴더는 수정하지 않고 가져다 쓴다.
"""
import cv2
import numpy as np

from . import detect  # noqa: F401  (leaf_bev 경로 등록)
from src.opening import Config, analyze  # noqa: E402  (leaf_bev/src)
from src.visualize import render  # noqa: E402

LONG_SIDE = 640          # 저장 이미지 긴 변
PAD = 0.25               # 자르기 여백 (배수구 bbox 대비)
JPEG_QUALITY = 85

DRAIN_BGR = (255, 120, 0)    # visualize.py 와 같은 색: 배수구 = 파랑
LEAF_BGR = (0, 140, 255)     #                        낙엽 = 주황


def crop_box(mask: np.ndarray, shape, pad: float = PAD):
    """마스크 bbox에 여백을 붙인 (y0, y1, x0, x1). 마스크가 비어 있으면 None."""
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    px, py = int((x1 - x0) * pad), int((y1 - y0) * pad)
    h, w = shape[:2]
    return max(0, y0 - py), min(h, y1 + py + 1), max(0, x0 - px), min(w, x1 + px + 1)


def _scaled(shape, s: float) -> tuple[int, int]:
    """(w, h) — photo와 seg가 같은 크기가 되도록 한곳에서 계산"""
    return max(1, int(shape[1] * s)), max(1, int(shape[0] * s))


def to_jpeg(img: np.ndarray, long_side: int = LONG_SIDE) -> bytes | None:
    s = min(1.0, long_side / max(img.shape[:2]))
    if s < 1:
        img = cv2.resize(img, _scaled(img.shape, s), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    return buf.tobytes() if ok else None


def photo_image(img: np.ndarray, drain_mask: np.ndarray) -> bytes | None:
    box = crop_box(drain_mask, img.shape)
    if box is None:
        return None
    y0, y1, x0, x1 = box
    return to_jpeg(img[y0:y1, x0:x1])


def _overlay(img, mask, color, alpha):
    m = mask > 0
    if m.any():
        img[m] = (img[m] * (1 - alpha) + np.array(color) * alpha).astype(np.uint8)


def seg_image(img: np.ndarray, drain_mask: np.ndarray, drain_conf: float,
              leaf_mask: np.ndarray | None) -> bytes | None:
    """선택된 배수구 + 낙엽 마스크를 칠하고 photo와 같은 영역만 잘라 낸다 (추론을 다시 하지 않음)."""
    box = crop_box(drain_mask, img.shape)
    if box is None:
        return None
    y0, y1, x0, x1 = box
    crop = img[y0:y1, x0:x1].copy()
    d = drain_mask[y0:y1, x0:x1]
    leaf = leaf_mask[y0:y1, x0:x1] if leaf_mask is not None else None
    s = min(1.0, LONG_SIDE / max(crop.shape[:2]))      # 선 두께·글자 크기를 저장 크기에 맞추려고 먼저 줄인다
    if s < 1:
        size = _scaled(crop.shape, s)
        crop = cv2.resize(crop, size, interpolation=cv2.INTER_AREA)
        d = cv2.resize(d, size, interpolation=cv2.INTER_NEAREST)
        if leaf is not None:
            leaf = cv2.resize(leaf, size, interpolation=cv2.INTER_NEAREST)

    _overlay(crop, d, DRAIN_BGR, 0.35)
    if leaf is not None:
        _overlay(crop, leaf, LEAF_BGR, 0.45)
    for m, color in ((d, DRAIN_BGR), (leaf, LEAF_BGR)):
        if m is not None and m.any():
            cnts, _ = cv2.findContours((m > 0).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cv2.drawContours(crop, cnts, -1, color, 2, cv2.LINE_AA)

    # 배수구 bbox 왼쪽 위에 'drain 0.79' 라벨 (YOLO 출력과 같은 형식)
    ys, xs = np.nonzero(d)
    if len(xs):
        label = f"drain {drain_conf:.2f}"
        (tw, th), base = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
        x, y = int(xs.min()), max(int(ys.min()), th + base + 4)
        cv2.rectangle(crop, (x, y - th - base - 4), (x + tw + 6, y), DRAIN_BGR, -1)
        cv2.putText(crop, label, (x + 3, y - base - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2, cv2.LINE_AA)
    return to_jpeg(crop)


def bev_image(img: np.ndarray, drain_mask: np.ndarray, leaf_mask: np.ndarray | None,
              panel_h: int = 420) -> bytes | None:
    """visualize.render() 결과에서 두 번째 패널(위에서 본 격자)만 잘라 낸다.
    격자 꼭짓점을 못 찾으면 None."""
    cfg = Config()
    res = analyze(img, drain_mask, leaf_mask, cfg)
    if res is None:
        return None
    canvas = render(img, res, cfg, [drain_mask], leaf_mask, "", panel_h=panel_h, curb=None, use_curb=False)
    # render 배치: [원본 패널 | 6px | BEV 패널 | 6px | 히트맵 패널] (세 패널 모두 높이 panel_h)
    fit_w = lambda shape: max(1, int(shape[1] * panel_h / shape[0]))   # noqa: E731  (visualize._fit_h 와 같은 계산)
    p1, p2 = fit_w(img.shape), fit_w(res.bev_img.shape)
    if canvas.shape[1] != p1 + 6 + p2 + 6 + p2:       # 배치가 바뀌었으면 잘못 자르지 않도록 포기
        return None
    return to_jpeg(canvas[:panel_h, p1 + 6:p1 + 6 + p2])


def make_views(img: np.ndarray, drain_mask: np.ndarray, drain_conf: float,
               leaf_mask: np.ndarray | None) -> dict[str, bytes]:
    """{'photo': ..., 'seg': ..., 'bev': ...} 중 만들어진 것만."""
    out = {"photo": photo_image(img, drain_mask),
           "seg": seg_image(img, drain_mask, drain_conf, leaf_mask),
           "bev": bev_image(img, drain_mask, leaf_mask)}
    return {k: v for k, v in out.items() if v}
