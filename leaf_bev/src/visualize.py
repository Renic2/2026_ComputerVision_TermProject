"""⑤ 결과 화면: [원본 + 검출] | [BEV + 청소 필요 칸] | [칸별 낙엽 밀집도 히트맵] + 하단 정보창"""
import os
from typing import List, Optional, Tuple

import cv2 as cv
import numpy as np

from .opening import Config, Result

STATUS = {   # (한글, 영문, BGR 색)
    "normal": ("정상", "NORMAL", (60, 180, 60)),
    "recommend": ("청소 권장", "CLEAN RECOMMENDED", (0, 160, 255)),
    "priority": ("우선 청소", "PRIORITY CLEAN", (40, 40, 230)),
}

_FONT_CANDIDATES = [
    "C:/Windows/Fonts/malgun.ttf", "C:/Windows/Fonts/malgunbd.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc", "/Library/Fonts/AppleGothic.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
]
_font_cache = {}


def _font(size):
    """한글 폰트를 찾으면 PIL로 한글 출력, 없으면 None → OpenCV 영문 출력."""
    if size in _font_cache:
        return _font_cache[size]
    f = None
    try:
        from PIL import ImageFont
        for p in _FONT_CANDIDATES:
            if os.path.exists(p):
                f = ImageFont.truetype(p, size)
                break
    except ImportError:
        pass
    _font_cache[size] = f
    return f


def has_korean() -> bool:
    return _font(20) is not None


def put_texts(img, items: List[Tuple[str, Tuple[int, int], int, Tuple[int, int, int]]]):
    """items: (text, (x, y_top), font_size, BGR)"""
    if has_korean():
        from PIL import Image, ImageDraw
        pil = Image.fromarray(cv.cvtColor(img, cv.COLOR_BGR2RGB))
        d = ImageDraw.Draw(pil)
        for text, (x, y), size, bgr in items:
            d.text((x, y), text, font=_font(size), fill=bgr[::-1])
        img[:] = cv.cvtColor(np.array(pil), cv.COLOR_RGB2BGR)
    else:
        for text, (x, y), size, bgr in items:
            cv.putText(img, text, (x, y + size), cv.FONT_HERSHEY_SIMPLEX, size / 32, bgr, 2, cv.LINE_AA)
    return img


def _overlay(img, mask, color, alpha=0.45):
    out = img.copy()
    col = np.zeros_like(img)
    col[:] = color
    m = mask > 0
    out[m] = cv.addWeighted(img, 1 - alpha, col, alpha, 0)[m]
    return out


def _fit_h(img, h):
    return cv.resize(img, (max(1, int(img.shape[1] * h / img.shape[0])), h))


def _title(img, text):
    cv.rectangle(img, (0, 0), (img.shape[1], 30), (30, 30, 30), -1)
    put_texts(img, [(text, (8, 4), 18, (255, 255, 255))])
    return img


def render(img, result: Optional[Result], cfg: Config, drains_all: List[np.ndarray] = (),
           leaf_raw: Optional[np.ndarray] = None, info: str = "", panel_h: int = 420,
           curb=None, use_curb: bool = True, fail_msg: Optional[str] = None) -> np.ndarray:
    ko = has_korean()
    lw = max(2, img.shape[1] // 400)
    # --- 패널 1: 원본 + 검출 결과
    p1 = img.copy()
    checks = curb.checks if (curb is not None and use_curb) else [None] * len(drains_all)
    for d, chk in zip(drains_all, checks):
        rejected = chk is not None and not chk.ok
        p1 = _overlay(p1, d, (150, 150, 150) if rejected else (255, 120, 0), 0.35 if rejected else 0.25)
    leaf_show = result.leaf_mask if result is not None else leaf_raw
    if leaf_show is not None:
        p1 = _overlay(p1, leaf_show, (0, 140, 255), 0.45)   # 낙엽 (주황)
    labels = []
    if curb is not None and use_curb:
        for ln in curb.lines:                                # 연석 후보 직선 (노랑)
            a, b = ln.endpoints()
            cv.line(p1, tuple(a.astype(int)), tuple(b.astype(int)), (0, 230, 255), lw + 1, cv.LINE_AA)
        for d, chk in zip(drains_all, checks):               # 제거된 배수구: 회색 테두리 + 이유
            if chk is not None and not chk.ok:
                cnts, _ = cv.findContours(d, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
                cv.drawContours(p1, cnts, -1, (160, 160, 160), lw)
                x, y, _, _ = cv.boundingRect(np.vstack(cnts))
                from .curb import REASON_KO
                reason = REASON_KO.get(chk.reason, chk.reason)
                labels.append(("X " + (reason if ko else chk.reason), (x, y)))
    if result is not None:
        c = result.corners.astype(np.int32)
        cv.polylines(p1, [c], True, (0, 255, 0), max(2, img.shape[1] // 400))
        for i, p in enumerate(c):
            cv.circle(p1, tuple(p), max(5, img.shape[1] // 200), (0, 255, 0), -1)
    p1 = _fit_h(p1, panel_h)
    sc = panel_h / img.shape[0]
    put_texts(p1, [(t, (int(x * sc), max(32, int(y * sc) - 22)), 16, (220, 220, 220)) for t, (x, y) in labels])
    p1 = _title(p1, "원본 + 검출 (파랑=배수구, 회색=제거, 노랑=연석, 주황=낙엽)" if ko else "Input + detection")

    if result is None:
        canvas = np.full((panel_h + 110, max(p1.shape[1], 900), 3), 40, np.uint8)
        canvas[:panel_h, :p1.shape[1]] = p1
        msg = fail_msg or ("배수구 격자를 찾지 못했습니다. m 키로 4점을 직접 클릭하세요." if ko else
                           "Grate not found. Press m to click 4 corners.")
        put_texts(canvas, [(msg, (15, panel_h + 20), 24, (0, 200, 255)), (info, (15, panel_h + 65), 16, (200, 200, 200))])
        return canvas

    # --- 패널 2: BEV + 낙엽 + 청소 필요 칸
    w, h = result.bev_size
    p2 = _overlay(result.bev_img, result.bev_leaf, (0, 140, 255), 0.45)
    mx, my = int(w * cfg.margin), int(h * cfg.margin)
    ys = np.linspace(my, h - my, cfg.grid_rows + 1).astype(int)
    xs = np.linspace(mx, w - mx, cfg.grid_cols + 1).astype(int)
    for i in range(cfg.grid_rows):
        for j in range(cfg.grid_cols):
            dirty = result.cell_cover[i, j] >= cfg.cell_dirty_thr
            cv.rectangle(p2, (xs[j], ys[i]), (xs[j + 1] - 1, ys[i + 1] - 1),
                         (0, 0, 255) if dirty else (255, 255, 255), 3 if dirty else 1)
    p2 = _title(_fit_h(p2, panel_h), "위에서 본 격자 (빨간 칸=청소 필요)" if ko else "Bird's-eye view (red=dirty)")

    # --- 패널 3: 칸별 낙엽 밀집도 히트맵
    heat = (result.cell_cover * 255).astype(np.uint8)
    heat = cv.resize(heat, (w, h), interpolation=cv.INTER_NEAREST)
    p3 = cv.applyColorMap(heat, cv.COLORMAP_JET)
    p3 = _fit_h(p3, panel_h)
    sx, sy = p3.shape[1] / cfg.grid_cols, p3.shape[0] / cfg.grid_rows
    fs = int(max(10, min(sx, sy) / 3.2))
    texts = []
    for i in range(cfg.grid_rows):
        for j in range(cfg.grid_cols):
            texts.append((f"{result.cell_cover[i, j] * 100:.0f}", (int(j * sx + sx * 0.25), int(i * sy + sy * 0.3)),
                          fs, (255, 255, 255)))
    put_texts(p3, texts)
    p3 = _title(p3, "칸별 낙엽 피복률 (%)" if ko else "Leaf coverage per cell (%)")

    gap = np.full((panel_h, 6, 3), 40, np.uint8)
    top = np.hstack([p1, gap, p2, gap, p3])

    # --- 하단 정보창
    bar = np.full((120, top.shape[1], 3), 35, np.uint8)
    name_ko, name_en, color = STATUS[result.status]
    cv.rectangle(bar, (10, 12), (330, 108), color, -1)
    n_cells = cfg.grid_rows * cfg.grid_cols
    if ko:
        items = [
            (name_ko, (25, 20), 34, (255, 255, 255)),
            (f"개구율 {result.open_ratio:.1f}%", (25, 66), 26, (255, 255, 255)),
            (f"원본 픽셀 기준(비교용): {result.open_ratio_baseline:.1f}%   |   "
             f"청소 필요 칸: {result.dirty_cells}/{n_cells}   |   꼭짓점: {result.corner_method}", (350, 18), 18, (230, 230, 230)),
            (f"기준: ≥{cfg.th_normal:.0f}% 정상 · {cfg.th_priority:.0f}~{cfg.th_normal:.0f}% 청소 권장 · "
             f"<{cfg.th_priority:.0f}% 우선 청소   |   낙엽 마스크: {cfg.refine}", (350, 50), 16, (190, 190, 190)),
            (info, (350, 80), 15, (150, 200, 255)),
        ]
    else:
        items = [
            (name_en, (20, 22), 22, (255, 255, 255)),
            (f"Open {result.open_ratio:.1f}%", (20, 64), 26, (255, 255, 255)),
            (f"Baseline(raw pixels): {result.open_ratio_baseline:.1f}% | dirty cells {result.dirty_cells}/{n_cells} | "
             f"corners: {result.corner_method}", (350, 15), 16, (230, 230, 230)),
            (f"mask: {cfg.refine}", (350, 50), 16, (190, 190, 190)),
            (info, (350, 80), 14, (150, 200, 255)),
        ]
    put_texts(bar, items)
    return np.vstack([top, bar])
