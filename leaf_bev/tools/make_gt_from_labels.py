"""
Roboflow 수동 라벨(YOLO-seg 폴리곤) → 정답 개구율 gt.csv 만들기

원리
  - 라벨의 drain 폴리곤 = 사람이 찍은 격자 4꼭짓점, leaf 폴리곤 = 사람이 칠한 낙엽 영역.
  - 격자는 평면이므로 4꼭짓점 Homography로 위에서 본 영상(BEV)을 만들면 픽셀 비율 = 실제 면적 비율.
    → 사람이 만든 꼭짓점·낙엽 마스크로 BEV 개구율을 계산한 값을 '정답'으로 쓴다.
  - 이 정답과 YOLO 자동 결과를 evaluate.py로 비교하면 자동 파이프라인 전체의 오차가 나온다.

제외: drain 라벨이 없거나 2개 이상인 사진 (evaluate.py는 사진당 배수구 1개 기준)

출력 (--split 폴더 안)
  gt.csv                          filename,gt_open_ratio
  masks/<이름>_drain.png, _leaf.png  라벨 마스크 (evaluate.py --masks 용)
  results/gt_vis/<이름>.jpg        확인용 그림 (초록=라벨 격자, 주황=라벨 낙엽)

실행 (leaf_bev 폴더에서):
    python tools/make_gt_from_labels.py --data datasets/drain-leaf-seg --split test
"""
import argparse
import csv
import glob
import os
import sys

import cv2 as cv
import numpy as np
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from src.homography import corners_from_mask, order_corners  # noqa: E402
from src.io_utils import IMG_EXT, imread, imwrite  # noqa: E402
from src.opening import Config, analyze  # noqa: E402


def read_polygons(label_path, w, h):
    """YOLO-seg 라벨 한 줄 = 'cls x1 y1 x2 y2 ...' (0~1 정규화) → [(cls, (N,2) 픽셀 좌표)]"""
    polys = []
    with open(label_path) as f:
        for line in f:
            v = line.split()
            if len(v) < 7:                       # 점 3개 미만은 폴리곤이 아님
                continue
            pts = np.array(v[1:], np.float32).reshape(-1, 2) * [w, h]
            polys.append((int(v[0]), pts))
    return polys


def drain_corners(pts, mask):
    """drain 폴리곤이 4점(Roboflow는 시작점을 끝에 한 번 더 넣기도 함)이면 그대로 꼭짓점으로,
    아니면 마스크에서 approxPolyDP로 4점을 구한다."""
    if len(pts) >= 2 and np.allclose(pts[0], pts[-1]):
        pts = pts[:-1]
    if len(pts) == 4:
        return order_corners(pts), "label4"
    q, method = corners_from_mask(mask)
    return q, "label_" + method


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="data.yaml 있는 폴더")
    ap.add_argument("--split", default="test")
    ap.add_argument("--vis", default=os.path.join(ROOT, "results", "gt_vis"))
    args = ap.parse_args()

    with open(os.path.join(args.data, "data.yaml"), encoding="utf-8") as f:
        names = yaml.safe_load(f)["names"]
    names = [n.lower() for n in (names.values() if isinstance(names, dict) else names)]
    drain_id, leaf_id = names.index("drain"), names.index("leaf")

    split_dir = os.path.join(args.data, args.split)
    mask_dir = os.path.join(split_dir, "masks")
    rows, skipped = [], []
    for p in sorted(glob.glob(os.path.join(split_dir, "images", "*"))):
        if not p.lower().endswith(IMG_EXT):
            continue
        stem = os.path.splitext(os.path.basename(p))[0]
        lbl = os.path.join(split_dir, "labels", stem + ".txt")
        img = imread(p)
        if img is None or not os.path.exists(lbl):
            skipped.append((stem, "이미지/라벨 없음"))
            continue
        h, w = img.shape[:2]
        polys = read_polygons(lbl, w, h)
        drains = [pts for c, pts in polys if c == drain_id]
        if len(drains) != 1:
            skipped.append((stem, f"drain 라벨 {len(drains)}개"))
            continue

        drain = np.zeros((h, w), np.uint8)
        cv.fillPoly(drain, [drains[0].astype(np.int32)], 255)
        leaf = np.zeros((h, w), np.uint8)
        for c, pts in polys:
            if c == leaf_id:
                cv.fillPoly(leaf, [pts.astype(np.int32)], 255)

        corners, method = drain_corners(drains[0], drain)
        if corners is None:
            skipped.append((stem, "꼭짓점 실패"))
            continue
        # 정답 = 라벨 꼭짓점 + 라벨 낙엽 마스크로 계산한 BEV 개구율 (낙엽 마스크 보정 없이 그대로)
        res = analyze(img, drain, leaf, Config(refine="yolo"), corners=corners)
        if res is None:
            skipped.append((stem, "Homography 실패"))
            continue
        fname = os.path.basename(p)
        rows.append(dict(filename=fname, gt_open_ratio=round(res.open_ratio, 2),
                         baseline=round(res.open_ratio_baseline, 2), corners=method))

        imwrite(os.path.join(mask_dir, stem + "_drain.png"), drain)
        imwrite(os.path.join(mask_dir, stem + "_leaf.png"), leaf)
        vis = img.copy()
        col = np.zeros_like(img)
        col[:] = (0, 140, 255)
        vis[leaf > 0] = cv.addWeighted(img, 0.55, col, 0.45, 0)[leaf > 0]
        lw = max(3, w // 400)
        cv.polylines(vis, [corners.astype(np.int32)], True, (0, 255, 0), lw)
        cv.putText(vis, f"GT open {res.open_ratio:.1f}%", (30, 40 + 3 * lw), cv.FONT_HERSHEY_SIMPLEX,
                   lw / 2.5, (0, 255, 255), lw, cv.LINE_AA)
        s = 1000 / max(h, w)
        imwrite(os.path.join(args.vis, stem + ".jpg"), cv.resize(vis, None, fx=s, fy=s, interpolation=cv.INTER_AREA))

    out = os.path.join(split_dir, "gt.csv")
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        wr = csv.DictWriter(f, fieldnames=["filename", "gt_open_ratio"])
        wr.writeheader()
        wr.writerows({k: r[k] for k in ("filename", "gt_open_ratio")} for r in rows)

    gt = np.array([r["gt_open_ratio"] for r in rows])
    print(f"정답 생성 {len(rows)}장, 제외 {len(skipped)}장")
    for s_, why in skipped:
        print(f"  제외: {s_} ({why})")
    print(f"꼭짓점 출처: " + ", ".join(f"{m} {sum(r['corners'] == m for r in rows)}"
                                     for m in sorted({r['corners'] for r in rows})))
    if len(gt):
        cfg = Config()
        print(f"정답 개구율 분포: 최소 {gt.min():.1f}%, 중앙 {np.median(gt):.1f}%, 최대 {gt.max():.1f}% | "
              f"정상 {np.sum(gt >= cfg.th_normal)}장, 청소 권장 "
              f"{np.sum((gt >= cfg.th_priority) & (gt < cfg.th_normal))}장, 우선 청소 {np.sum(gt < cfg.th_priority)}장")
    print(f"저장: {out}, {mask_dir}/, {args.vis}/")


if __name__ == "__main__":
    main()
