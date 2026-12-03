"""
배수구 검출 비교 실험 (제안서 3.2: YOLO 단독 vs YOLO + 연석·도로 기하 제약)

Roboflow에서 데이터셋을 'YOLOv8/YOLO11/YOLO26 (segmentation)' 형식으로 Export 하면
    dataset/
      data.yaml            (names: [drain, leaf] 등)
      test/images/*.jpg
      test/labels/*.txt    (cls x1 y1 x2 y2 ... 정규화된 폴리곤)
구조가 된다. 정답 drain 폴리곤과 예측 drain 마스크를 IoU로 1:1 매칭해서
Precision / Recall / F1 / 사진당 오탐 수를 두 방식으로 비교한다.

  * --negatives : 배수구가 없는 '헷갈리는 사진'(맨홀, 점자블록, 환기구 철망 등) 폴더.
                  정답이 없으므로 여기서 나온 배수구 검출은 전부 오탐(FP)으로 센다.
                  연석 제약의 효과는 이런 사진이 있어야 잘 드러난다.

실행:
    python evaluate_detection.py --data datasets/drain-leaf-seg --split test
    python evaluate_detection.py --data datasets/drain-leaf-seg --split test --negatives data/negatives --vis
"""
import argparse
import csv
import glob
import os

import cv2 as cv
import numpy as np
import yaml

from src.curb import CurbConfig, apply_curb_constraint
from src.detector import YoloSegDetector
from src.io_utils import IMG_EXT, imread, imwrite


def load_gt(label_path, shape, drain_id):
    h, w = shape[:2]
    masks = []
    if not os.path.exists(label_path):
        return masks
    with open(label_path) as f:
        for line in f:
            v = line.split()
            if len(v) < 7 or int(v[0]) != drain_id:      # 폴리곤(최소 3점)만, drain 클래스만
                continue
            pts = (np.array(v[1:], np.float32).reshape(-1, 2) * [w, h]).astype(np.int32)
            m = np.zeros((h, w), np.uint8)
            cv.fillPoly(m, [pts], 255)
            masks.append(m)
    return masks


def iou(a, b):
    inter = cv.countNonZero(a & b)
    return inter / max(cv.countNonZero(a | b), 1)


def match(preds, gts, thr):
    """IoU 큰 쌍부터 1:1 매칭 → (TP, FP, FN)"""
    pairs = sorted(((iou(p, g), i, j) for i, p in enumerate(preds) for j, g in enumerate(gts)), reverse=True)
    up, ug, tp = set(), set(), 0
    for v, i, j in pairs:
        if v < thr:
            break
        if i in up or j in ug:
            continue
        up.add(i), ug.add(j)
        tp += 1
    return tp, len(preds) - tp, len(gts) - tp


def prf(tp, fp, fn):
    p = tp / max(tp + fp, 1)
    r = tp / max(tp + fn, 1)
    return p, r, 2 * p * r / max(p + r, 1e-9)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="Roboflow export 폴더 (data.yaml 있는 곳)")
    ap.add_argument("--split", default="test")
    ap.add_argument("--negatives", help="배수구 없는 헷갈리는 사진 폴더 (선택)")
    ap.add_argument("--weights", default="weights/best.pt")
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--imgsz", type=int, default=None, help="생략하면 모델에 저장된 학습 크기")
    ap.add_argument("--iou", type=float, default=0.5)
    ap.add_argument("--vis", action="store_true", help="연석 제약이 결과를 바꾼 사진을 results/det_vis/에 저장")
    ap.add_argument("--out", default="results/eval_detection.csv")
    args = ap.parse_args()

    with open(os.path.join(args.data, "data.yaml"), encoding="utf-8") as f:
        names = yaml.safe_load(f)["names"]
    names = list(names.values()) if isinstance(names, dict) else list(names)
    drain_id = [n.lower() for n in names].index("drain")

    det = YoloSegDetector(args.weights, args.conf, args.imgsz)
    ccfg = CurbConfig()

    items = []
    img_dir = os.path.join(args.data, args.split, "images")
    for p in sorted(glob.glob(os.path.join(img_dir, "*"))):
        if p.lower().endswith(IMG_EXT):
            lbl = os.path.join(args.data, args.split, "labels", os.path.splitext(os.path.basename(p))[0] + ".txt")
            items.append((p, lbl, "pos"))
    if args.negatives:
        for p in sorted(glob.glob(os.path.join(args.negatives, "*"))):
            if p.lower().endswith(IMG_EXT):
                items.append((p, None, "neg"))
    print(f"평가 이미지 {len(items)}장 (데이터셋 {sum(t == 'pos' for *_, t in items)}, 헷갈리는 사진 "
          f"{sum(t == 'neg' for *_, t in items)})")

    tot = {"yolo": np.zeros(3, int), "curb": np.zeros(3, int)}
    rows, dropped_tp = [], 0
    from collections import Counter
    reasons = Counter()
    for p, lbl, kind in items:
        img = imread(p)
        if img is None:
            continue
        gts = load_gt(lbl, img.shape, drain_id) if lbl else []
        d = det(img)
        cr = apply_curb_constraint(img, d.drains, d.leaf_mask, ccfg)
        kept = [m for m, c in zip(d.drains, cr.checks) if c.ok]
        reasons.update(c.reason for c in cr.checks)
        r_y = match(d.drains, gts, args.iou)
        r_c = match(kept, gts, args.iou)
        tot["yolo"] += r_y
        tot["curb"] += r_c
        dropped_tp += max(r_y[0] - r_c[0], 0)                 # 연석 제약이 잘못 버린 진짜 배수구
        rows.append(dict(image=os.path.basename(p), kind=kind, gt=len(gts), pred=len(d.drains), kept=len(kept),
                         tp_yolo=r_y[0], fp_yolo=r_y[1], fn_yolo=r_y[2],
                         tp_curb=r_c[0], fp_curb=r_c[1], fn_curb=r_c[2], curb_lines=len(cr.lines),
                         reasons="|".join(c.reason for c in cr.checks)))
        if args.vis and r_y != r_c:
            vis = img.copy()
            for g in gts:
                cs, _ = cv.findContours(g, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
                cv.drawContours(vis, cs, -1, (0, 255, 0), 3)          # 정답: 초록
            for m, c in zip(d.drains, cr.checks):
                cs, _ = cv.findContours(m, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
                cv.drawContours(vis, cs, -1, (255, 120, 0) if c.ok else (128, 128, 128), 3)  # 통과 파랑 / 제거 회색
            for ln in cr.lines:
                a, b = ln.endpoints()
                cv.line(vis, tuple(a.astype(int)), tuple(b.astype(int)), (0, 230, 255), 3)
            imwrite(os.path.join("results", "det_vis", os.path.basename(p)), vis)

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    n = len(rows)
    print(f"\n{'방식':<14}{'TP':>5}{'FP':>5}{'FN':>5}{'Precision':>11}{'Recall':>9}{'F1':>8}{'사진당 FP':>10}")
    for k, name in (("yolo", "YOLO 단독"), ("curb", "YOLO+연석")):
        tp, fp, fn = tot[k]
        p, r, f1 = prf(tp, fp, fn)
        print(f"{name:<12}{tp:>5}{fp:>5}{fn:>5}{p:>11.3f}{r:>9.3f}{f1:>8.3f}{fp / max(n, 1):>10.2f}")
    print(f"\n연석 제약이 잘못 버린 진짜 배수구: {dropped_tp}개")
    print("검출별 판정 사유: " + ", ".join(f"{k} {v}" for k, v in reasons.most_common()))
    print(f"상세: {args.out}" + ("  |  바뀐 사진: results/det_vis/" if args.vis else ""))


if __name__ == "__main__":
    main()
