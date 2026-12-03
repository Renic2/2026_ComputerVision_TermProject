"""
정량 평가 (제안서 3.1 / 3.2 비교 실험용)

정답 개구율을 아는 사진 폴더(제안서의 '피복률 0·25·50·75·100% 통제 실험')를 넣으면
  - 개구율 MAE: 원본 픽셀 기준(baseline) vs Homography BEV 기준(제안)
  - 낙엽 마스크 모드별 MAE: yolo / hsv / union / intersect
  - 상태(정상/청소 권장/우선 청소) 정확도
를 계산하고 CSV로 저장한다.

gt.csv 형식 (헤더 필수):
    filename,gt_open_ratio
    drain01_0.jpg,100
    drain01_50.jpg,48.5

실행:
    python evaluate.py --images data/test --gt data/test/gt.csv
    python evaluate.py --images samples/synth --gt samples/synth/gt.csv --masks samples/synth/masks   (YOLO 대신 정답/라벨 마스크)
"""
import argparse
import csv
import os

import numpy as np

from src.detector import Detection
from src.io_utils import imread
from src.opening import REFINE_MODES, Config, analyze, classify


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--weights", default="weights/best.pt")
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--imgsz", type=int, default=None, help="생략하면 모델에 저장된 학습 크기")
    ap.add_argument("--masks", help="<이름>_drain.png, <이름>_leaf.png 마스크 폴더 (YOLO 대신 사용)")
    ap.add_argument("--aspect", type=float, default=None)
    ap.add_argument("--out", default="results/eval.csv")
    args = ap.parse_args()

    detector = None
    if not args.masks:
        from src.detector import YoloSegDetector
        detector = YoloSegDetector(args.weights, args.conf, args.imgsz)
    # (낙엽 마스크 모드, 낙엽으로 격자 외곽 복원 여부) 조합별로 비교
    combos = [(m, True) for m in REFINE_MODES] + [("yolo", False), ("intersect", False)]
    key = lambda m, f: f"{m}{'' if f else '_nofill'}"

    with open(args.gt, encoding="utf-8-sig") as f:
        gts = [(r["filename"], float(r["gt_open_ratio"])) for r in csv.DictReader(f)]

    rows, fails = [], []
    for fname, gt in gts:
        img = imread(os.path.join(args.images, fname))
        if img is None:
            print(f"[skip] {fname}")
            continue
        stem = os.path.splitext(fname)[0]
        if args.masks:
            dm = imread(os.path.join(args.masks, stem + "_drain.png"), 0)
            lm = imread(os.path.join(args.masks, stem + "_leaf.png"), 0)
            det = Detection(drains=[dm] if dm is not None and dm.any() else [], leaf_mask=lm, source="mask")
        else:
            det = detector(img)
        if not det.drains:
            fails.append(fname)
            continue
        row = dict(filename=fname, gt=gt)
        for m, fill in combos:
            res = analyze(img, det.drains[0], det.leaf_mask, Config(refine=m, fill_leaf=fill, aspect=args.aspect))
            if res is None:
                break
            row[f"bev_{key(m, fill)}"] = res.open_ratio
            row[f"raw_{key(m, fill)}"] = res.open_ratio_baseline
        else:
            rows.append(row)
            continue
        fails.append(fname)

    if not rows:
        print("평가할 결과가 없습니다.")
        return
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    cfg = Config()
    gt = np.array([r["gt"] for r in rows])
    gt_status = [classify(g, cfg) for g in gt]
    print(f"\n평가 이미지 {len(rows)}장, 꼭짓점/검출 실패 {len(fails)}장 {fails if fails else ''}")
    print("(_nofill = 낙엽으로 격자 외곽 복원 끔)")
    print(f"{'설정':<18} {'원본기준 MAE':>12} {'BEV MAE':>10} {'상태 정확도(원본)':>16} {'상태 정확도(BEV)':>16}")
    for m, fill in combos:
        k = key(m, fill)
        raw = np.array([r[f"raw_{k}"] for r in rows])
        bev = np.array([r[f"bev_{k}"] for r in rows])
        acc_r = np.mean([classify(b, cfg) == s for b, s in zip(raw, gt_status)])
        acc_b = np.mean([classify(b, cfg) == s for b, s in zip(bev, gt_status)])
        print(f"{k:<18} {np.abs(raw - gt).mean():>10.2f}%p {np.abs(bev - gt).mean():>8.2f}%p "
              f"{acc_r * 100:>15.1f}% {acc_b * 100:>15.1f}%")
    print(f"\n상세 결과: {args.out}")


if __name__ == "__main__":
    main()
