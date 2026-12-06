"""YOLO-seg 추론 → 마스크.

추론 코드는 leaf_bev/src/detector.py 를 그대로 가져다 쓴다 (leaf_bev 폴더는 수정하지 않음).
leaf_bev 쪽 출력 Detection:
    drains      : List[H×W uint8 0/255]  배수구 인스턴스 마스크, 모델 confidence 높은 순
    drain_confs : List[float]            drains와 같은 순서
    leaf_mask   : H×W uint8 0/255         모든 leaf 인스턴스 합집합 (None일 수 있음)
"""
import sys
from pathlib import Path

LEAF_BEV_DIR = Path(__file__).resolve().parent.parent / "leaf_bev"
if str(LEAF_BEV_DIR) not in sys.path:
    sys.path.insert(0, str(LEAF_BEV_DIR))

from src.detector import Detection, YoloSegDetector  # noqa: E402  (leaf_bev/src)

__all__ = ["Detection", "YoloSegDetector", "LEAF_BEV_DIR"]
