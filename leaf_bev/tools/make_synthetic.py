"""
정답 개구율을 아는 합성 테스트 이미지 생성기 (코드 검증용)

위에서 본 격자에 낙엽을 일부러 '먼 쪽' 또는 '가까운 쪽'에 몰아서 뿌린 뒤,
비스듬한 카메라 시점으로 warp → 원근 왜곡이 개구율을 얼마나 틀리게 만드는지 확인할 수 있다.

    python tools/make_synthetic.py --n 30 --out samples/synth
    python tools/make_synthetic.py --n 30 --out samples/synth_noisy --noisy   (YOLO처럼 부정확한 마스크)
"""
import argparse
import csv
import os
import sys

import cv2 as cv
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.io_utils import imwrite  # noqa: E402

GW, GH = 500, 400   # 위에서 본 격자 크기 (픽셀) — 가로/세로 = 1.25
MARGIN = 0.02       # src/opening.py Config.margin 과 동일


def make_grate(rng):
    g = np.full((GH, GW, 3), 105, np.uint8)
    g = cv.add(g, rng.integers(0, 25, g.shape, dtype=np.uint8))
    cv.rectangle(g, (0, 0), (GW - 1, GH - 1), (70, 70, 70), 14)
    for y in range(30, GH - 30, 24):            # 가로 슬롯(개구부)
        cv.rectangle(g, (30, y), (GW - 30, y + 12), (25, 25, 25), -1)
    return g


def leaf_color(rng):
    hue = rng.choice([8, 15, 22, 28, 2, 172])
    hsv = np.uint8([[[hue, rng.integers(120, 240), rng.integers(90, 230)]]])
    return tuple(int(c) for c in cv.cvtColor(hsv, cv.COLOR_HSV2BGR)[0, 0])


def scatter_leaves(img, mask, rng, target, bias, area=None):
    """target 피복률에 도달할 때까지 타원 낙엽을 뿌린다. bias: 'far'(위쪽) / 'near'(아래쪽) / 'none'"""
    h, w = mask.shape
    inner = np.zeros_like(mask)
    inner[int(h * MARGIN):h - int(h * MARGIN), int(w * MARGIN):w - int(w * MARGIN)] = 255
    for _ in range(3000):
        if cv.countNonZero(mask & inner) / cv.countNonZero(inner) >= target:
            break
        x = rng.integers(0, w)
        if bias == "far":
            y = int(abs(rng.normal(0, h * 0.35))) % h
        elif bias == "near":
            y = h - 1 - int(abs(rng.normal(0, h * 0.35))) % h
        else:
            y = rng.integers(0, h)
        ax = (int(rng.integers(14, 40)), int(rng.integers(8, 22)))
        ang = int(rng.integers(0, 180))
        col = leaf_color(rng)
        cv.ellipse(img, (int(x), int(y)), ax, ang, 0, 360, col, -1)
        cv.ellipse(mask, (int(x), int(y)), ax, ang, 0, 360, 255, -1)
        cv.line(img, (int(x - ax[0] * 0.8), int(y)), (int(x + ax[0] * 0.8), int(y)),
                tuple(int(c * 0.6) for c in col), 1)
    return 100.0 * (1 - cv.countNonZero(mask & inner) / cv.countNonZero(inner))


def yolo_like(mask, rng):
    """YOLO-seg 마스크 흉내: 경계가 뭉툭하게 부풀고 일부 작은 낙엽은 놓침."""
    n, lab, stats, _ = cv.connectedComponentsWithStats(mask)
    out = np.zeros_like(mask)
    for i in range(1, n):
        if stats[i, cv.CC_STAT_AREA] < 400 and rng.random() < 0.3:
            continue                                   # 작은 낙엽 놓침 (FN)
        out[lab == i] = 255
    k = int(rng.integers(5, 11))
    out = cv.dilate(out, cv.getStructuringElement(cv.MORPH_ELLIPSE, (k, k)))   # 부풀림 (FP)
    return cv.threshold(cv.GaussianBlur(out, (9, 9), 0), 127, 255, cv.THRESH_BINARY)[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--out", default="samples/synth")
    ap.add_argument("--noisy", action="store_true")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)
    os.makedirs(os.path.join(args.out, "masks"), exist_ok=True)
    W, H = 1280, 960
    rows = []
    for k in range(args.n):
        grate = make_grate(rng)
        leaf_top = np.zeros((GH, GW), np.uint8)
        target = [0.0, 0.25, 0.5, 0.75, 0.95][k % 5]
        bias = ["far", "near", "none"][k % 3]
        gt_open = scatter_leaves(grate, leaf_top, rng, target, bias)

        # 비스듬히 내려다보는 카메라: 먼 변(위)은 짧고 가까운 변(아래)은 길게
        cx = W / 2 + rng.uniform(-120, 120)
        top_y, bot_y = rng.uniform(330, 420), rng.uniform(760, 880)
        top_half, bot_half = rng.uniform(150, 220), rng.uniform(330, 420)
        skew = rng.uniform(-60, 60)
        dst = np.float32([[cx - top_half + skew, top_y], [cx + top_half + skew, top_y],
                          [cx + bot_half, bot_y], [cx - bot_half, bot_y]])
        src = np.float32([[0, 0], [GW - 1, 0], [GW - 1, GH - 1], [0, GH - 1]])
        Hm = cv.getPerspectiveTransform(src, dst)

        scene = np.full((H, W, 3), 80, np.uint8)
        scene = cv.add(scene, rng.integers(0, 40, scene.shape, dtype=np.uint8))
        scene = cv.GaussianBlur(scene, (3, 3), 0)
        cv.rectangle(scene, (0, 0), (W, 250), (150, 150, 145), -1)             # 연석/보도
        wg = cv.warpPerspective(grate, Hm, (W, H))
        drain = cv.warpPerspective(np.full((GH, GW), 255, np.uint8), Hm, (W, H), flags=cv.INTER_NEAREST)
        scene[drain > 0] = wg[drain > 0]
        leaf = cv.warpPerspective(leaf_top, Hm, (W, H), flags=cv.INTER_NEAREST)
        # 격자 밖 도로 위 낙엽 (개구율에 영향을 주면 안 됨)
        road_leaf = np.zeros((H, W), np.uint8)
        for _ in range(int(rng.integers(3, 12))):
            x, y = int(rng.integers(0, W)), int(rng.integers(260, H))
            if drain[y, x]:
                continue
            ax = (int(rng.integers(15, 40)), int(rng.integers(8, 20)))
            cv.ellipse(scene, (x, y), ax, int(rng.integers(0, 180)), 0, 360, leaf_color(rng), -1)
            cv.ellipse(road_leaf, (x, y), ax, 0, 0, 360, 255, -1)
        leaf = leaf | (road_leaf & ~drain)

        if args.noisy:
            leaf = yolo_like(leaf, rng)
            drain = cv.erode(drain, np.ones((7, 7), np.uint8)) if rng.random() < 0.5 else drain
            if rng.random() < 0.5:
                drain = drain & ~leaf      # 낙엽이 격자 마스크를 파먹는 경우 (YOLO에서 흔함)

        name = f"synth_{k:03d}.jpg"
        imwrite(os.path.join(args.out, name), scene)
        imwrite(os.path.join(args.out, "masks", f"synth_{k:03d}_drain.png"), drain)
        imwrite(os.path.join(args.out, "masks", f"synth_{k:03d}_leaf.png"), leaf)
        rows.append(dict(filename=name, gt_open_ratio=round(gt_open, 2), bias=bias))
    with open(os.path.join(args.out, "gt.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["filename", "gt_open_ratio", "bias"])
        w.writeheader()
        w.writerows(rows)
    print(f"{args.n}장 생성 → {args.out}")


if __name__ == "__main__":
    main()
