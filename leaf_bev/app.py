"""
배수구 개구율 분석 데모
  사진 업로드 → YOLO-seg(drain, leaf) → 격자 4꼭짓점 → Homography BEV → 개구율·칸별 밀집도 → 상태 표시

실행:  python app.py                       (파일 선택 창이 뜸)
       python app.py --image samples/x.jpg --refine union

키:  o 다른 사진 열기 | m 꼭짓점 4점 직접 클릭 | a 자동 꼭짓점으로 복귀 | n 다음 배수구
     f 낙엽 마스크 모드 변경(yolo→hsv→union→intersect) | c 연석 제약 켜기/끄기
     g 낙엽으로 격자 외곽 복원 켜기/끄기 | s 결과 저장 | q/ESC 종료
"""
import argparse
import json
import os
import time

import cv2 as cv
import numpy as np

from src.curb import CurbConfig, apply_curb_constraint
from src.detector import Detection, YoloSegDetector, hsv_leaf_mask
from src.homography import pick_corners_manually
from src.io_utils import ask_image_path, imread, imwrite
from src.opening import REFINE_MODES, Config, analyze
from src.visualize import render

WIN = "Drain Opening Ratio"
# 어느 폴더에서 실행해도 weights/, results/ 를 찾도록 app.py 위치 기준 경로 사용
ROOT = os.path.dirname(os.path.abspath(__file__))
KEYS = "o:열기 m:수동4점 a:자동 n:다음배수구 f:마스크 c:연석제약 g:낙엽합치기 s:저장 q:종료"


def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", help="입력 이미지 (생략하면 파일 선택 창)")
    ap.add_argument("--weights", default=os.path.join(ROOT, "weights", "best.pt"), help="YOLO-seg 가중치")
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--imgsz", type=int, default=640, help="학습 때 쓴 입력 크기 (Roboflow 기본 640)")
    ap.add_argument("--refine", default="yolo", choices=REFINE_MODES)
    ap.add_argument("--grid", default="4x8", help="칸 나누기 ROWSxCOLS")
    ap.add_argument("--aspect", type=float, default=None, help="격자 실제 가로/세로 비 (예: 500x400mm → 1.25)")
    ap.add_argument("--save-dir", default=os.path.join(ROOT, "results"))
    ap.add_argument("--no-curb", action="store_true", help="연석 직선 제약 끄기")
    ap.add_argument("--no-fill", action="store_true", help="낙엽으로 격자 외곽 복원 끄기")
    return ap.parse_args()


def load_detector(args):
    if not os.path.exists(args.weights):
        print(f"[!] {args.weights} 없음 → HSV 모드 (배수구는 m 키로 4점 클릭)")
        return None
    try:
        return YoloSegDetector(args.weights, args.conf, args.imgsz)
    except ImportError:
        print("[!] ultralytics 미설치 (pip install ultralytics) → HSV 모드")
    except Exception as e:
        print(f"[!] 모델 로드 실패: {e} → HSV 모드")
    return None


def detect(detector, img):
    if detector is None:
        return Detection(leaf_mask=hsv_leaf_mask(img), source="hsv")
    t = time.time()
    det = detector(img)
    print(f"  YOLO: 배수구 {len(det.drains)}개, 낙엽 픽셀 {cv.countNonZero(det.leaf_mask)} ({time.time() - t:.2f}s)")
    return det


def main():
    args = parse_args()
    rows, cols = map(int, args.grid.lower().split("x"))
    cfg = Config(grid_rows=rows, grid_cols=cols, aspect=args.aspect, refine=args.refine,
                 fill_leaf=not args.no_fill)
    ccfg = CurbConfig()
    detector = load_detector(args)
    if detector is None and cfg.refine == "yolo":
        cfg.refine = "hsv"

    path = args.image or ask_image_path()
    if not path:
        return
    cv.namedWindow(WIN, cv.WINDOW_NORMAL)

    state = dict(img=None, det=None, idx=0, manual=None, path=None, curb=None, use_curb=not args.no_curb)

    def load(p):
        img = imread(p)
        if img is None:
            print(f"[!] 이미지를 읽을 수 없음: {p}")
            return False
        print(f"[+] {p}")
        det = detect(detector, img)
        curb = apply_curb_constraint(img, det.drains, det.leaf_mask, ccfg)
        print(f"  연석 확인 통과 {sum(c.ok for c in curb.checks)}/{len(det.drains)} "
              + " ".join(f"[{i + 1}:{c.reason}]" for i, c in enumerate(curb.checks)))
        state.update(img=img, det=det, idx=0, manual=None, path=p, curb=curb)
        return True

    if not load(path):
        return

    while True:
        img, det, curb = state["img"], state["det"], state["curb"]
        # 연석 제약을 통과한 배수구만 후보로 사용 (신뢰도 순서 유지)
        valid = [i for i in range(len(det.drains)) if not state["use_curb"] or curb.checks[i].ok]
        n = len(valid)
        state["idx"] = min(state["idx"], max(n - 1, 0))
        drain = det.drains[valid[state["idx"]]] if n else None
        res = analyze(img, drain, det.leaf_mask, cfg, corners=state["manual"])
        curb_txt = (f"연석제약 ON·통과 {n}/{len(det.drains)}" if state["use_curb"] else "연석제약 OFF")
        fill_txt = "낙엽합치기 ON" if cfg.fill_leaf else "낙엽합치기 OFF"
        info = f"[{det.source}] 배수구 {state['idx'] + 1 if n else 0}/{n} | {curb_txt} | {fill_txt} | {KEYS}"
        fail = None
        if res is None and det.drains and not n:
            fail = "연석 제약으로 모든 배수구가 제거됐어요. c로 끄거나 m으로 직접 지정하세요."
        canvas = render(img, res, cfg, det.drains, det.leaf_mask, info,
                        curb=curb, use_curb=state["use_curb"], fail_msg=fail)
        cv.imshow(WIN, canvas)
        cv.resizeWindow(WIN, min(canvas.shape[1], 1700), int(canvas.shape[0] * min(1.0, 1700 / canvas.shape[1])))
        if res is not None:
            print(f"  개구율 {res.open_ratio:.1f}% (원본기준 {res.open_ratio_baseline:.1f}%) → {res.status}")

        key = cv.waitKey(0) & 0xFF
        if key in (ord('q'), 27):
            break
        elif key == ord('o'):
            p = ask_image_path()
            if p:
                load(p)
        elif key == ord('m'):
            c = pick_corners_manually(img)
            if c is not None:
                state["manual"] = c
        elif key == ord('a'):
            state["manual"] = None
        elif key == ord('n') and n:
            state["idx"] = (state["idx"] + 1) % n
            state["manual"] = None
        elif key == ord('c'):
            state["use_curb"] = not state["use_curb"]
            state["idx"], state["manual"] = 0, None
        elif key == ord('g'):
            cfg.fill_leaf = not cfg.fill_leaf
        elif key == ord('f'):
            modes = REFINE_MODES if detector is not None else ("hsv",)
            cfg.refine = modes[(modes.index(cfg.refine) + 1) % len(modes)] if cfg.refine in modes else modes[0]
        elif key == ord('s') and res is not None:
            stem = os.path.splitext(os.path.basename(state["path"]))[0]
            out = os.path.join(args.save_dir, stem)
            imwrite(out + "_result.png", canvas)
            imwrite(out + "_bev.png", res.bev_img)
            with open(out + "_result.json", "w", encoding="utf-8") as f:
                json.dump(dict(image=state["path"], open_ratio=round(res.open_ratio, 2),
                               open_ratio_baseline=round(res.open_ratio_baseline, 2), status=res.status,
                               dirty_cells=res.dirty_cells, grid=[rows, cols], refine=cfg.refine,
                               fill_leaf=cfg.fill_leaf, use_curb=state["use_curb"],
                               curb_checks=[dict(ok=c.ok, reason=c.reason) for c in curb.checks],
                               corners=res.corners.round(1).tolist(), corner_method=res.corner_method,
                               cell_cover=np.round(res.cell_cover, 3).tolist()), f, ensure_ascii=False, indent=2)
            print(f"  저장: {out}_result.png / _bev.png / _result.json")
    cv.destroyAllWindows()


if __name__ == "__main__":
    main()
