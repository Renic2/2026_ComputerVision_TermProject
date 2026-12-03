"""
① 검출 단계: YOLO-seg(클래스 drain, leaf)로 배수구/낙엽 픽셀 마스크를 얻는다.

- YoloSegDetector : Roboflow에서 export했거나 직접 학습한 Ultralytics best.pt 사용
- hsv_leaf_mask   : 색상(HSV) 기반 낙엽 분할 (L02/L03 색공간 내용)
                    → 모델이 없을 때 대체용, 그리고 YOLO 마스크 보정용
"""
from dataclasses import dataclass, field
from typing import List, Optional

import cv2 as cv
import numpy as np


@dataclass
class Detection:
    drains: List[np.ndarray] = field(default_factory=list)       # 배수구 인스턴스별 마스크 (uint8, 0/255)
    drain_confs: List[float] = field(default_factory=list)
    leaf_mask: Optional[np.ndarray] = None                      # 모든 낙엽 인스턴스 합집합 (uint8, 0/255)
    source: str = "none"                                         # 'yolo' | 'hsv' | 'gt'


class YoloSegDetector:
    """Ultralytics YOLO-seg 추론. 클래스 이름은 'drain', 'leaf' (대소문자 무관)."""

    def __init__(self, weights: str, conf: float = 0.25, imgsz: Optional[int] = None,
                 drain_name: str = "drain", leaf_name: str = "leaf"):
        from ultralytics import YOLO   # 설치 안 돼 있으면 ImportError → app.py에서 HSV 모드로 전환
        self.model = YOLO(weights)
        # 입력 크기: YOLO는 학습 때와 같은 크기로 넣어야 마스크가 가장 정확하다.
        # 지정하지 않으면 가중치 파일(.pt)에 저장된 학습 설정(train_args.imgsz)을 그대로 쓴다.
        if imgsz is None:
            args = (getattr(self.model, "ckpt", None) or {}).get("train_args", {})
            imgsz = int(args.get("imgsz") or 640)
        self.conf, self.imgsz = conf, imgsz
        names = {i: n.lower() for i, n in self.model.names.items()}
        self.drain_ids = [i for i, n in names.items() if n == drain_name.lower()]
        self.leaf_ids = [i for i, n in names.items() if n == leaf_name.lower()]
        if not self.drain_ids or not self.leaf_ids:
            raise ValueError(f"모델 클래스 이름 확인 필요: {self.model.names}")

    def __call__(self, img: np.ndarray) -> Detection:
        h, w = img.shape[:2]
        r = self.model.predict(img, conf=self.conf, imgsz=self.imgsz, verbose=False)[0]
        det = Detection(leaf_mask=np.zeros((h, w), np.uint8), source="yolo")
        if r.masks is None:
            return det
        classes = r.boxes.cls.cpu().numpy().astype(int)
        confs = r.boxes.conf.cpu().numpy()
        # masks.xy : 원본 이미지 좌표계의 폴리곤 → 해상도 손실 없이 마스크를 다시 그린다
        for poly, c, s in zip(r.masks.xy, classes, confs):
            if len(poly) < 3:
                continue
            m = np.zeros((h, w), np.uint8)
            cv.fillPoly(m, [poly.astype(np.int32)], 255)
            if c in self.drain_ids:
                det.drains.append(m)
                det.drain_confs.append(float(s))
            elif c in self.leaf_ids:
                det.leaf_mask |= m
        # 신뢰도 높은 배수구부터 정렬
        order = np.argsort(det.drain_confs)[::-1]
        det.drains = [det.drains[i] for i in order]
        det.drain_confs = [det.drain_confs[i] for i in order]
        return det


def hsv_leaf_mask(img: np.ndarray) -> np.ndarray:
    """가을 낙엽(노랑·주황·빨강·갈색)을 HSV 범위로 분할한다.

    OpenCV HSV: H 0~180, S/V 0~255
      - 노랑~주황~갈색 : H 5~35, 채도가 어느 정도 있어야 함 (회색 아스팔트/철제 격자 제외)
      - 빨강          : H 0~5, 165~180 (색상환 경계를 넘어가므로 두 구간)
    """
    hsv = cv.cvtColor(img, cv.COLOR_BGR2HSV)
    yellow_brown = cv.inRange(hsv, (5, 70, 50), (35, 255, 255))
    red1 = cv.inRange(hsv, (0, 90, 50), (5, 255, 255))
    red2 = cv.inRange(hsv, (165, 90, 50), (180, 255, 255))
    m = yellow_brown | red1 | red2
    k = cv.getStructuringElement(cv.MORPH_ELLIPSE, (5, 5))
    m = cv.morphologyEx(m, cv.MORPH_OPEN, k)    # 작은 잡음 제거
    m = cv.morphologyEx(m, cv.MORPH_CLOSE, k)   # 낙엽 안의 작은 구멍 메우기
    return m
