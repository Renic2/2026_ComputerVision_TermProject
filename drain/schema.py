"""모듈 출력 데이터 구조 (docs/SPEC.md 3절). 형식을 바꾸려면 먼저 팀과 상의할 것."""
from dataclasses import dataclass

import numpy as np


@dataclass
class DrainResult:
    drain_id: int                       # 이미지 내 인스턴스 번호
    open_ratio: float | None            # 개구율 0~1. truncated면 None
    open_ratio_rectified: float | None  # 정면화 후 개구율 (텀프)
    corners: list[tuple[float, float]]  # 픽셀 좌표 4점, 좌하→우하→우상→좌상 (원점 좌상단)
    mask: np.ndarray                    # drain 마스크 (H×W bool), 저장 시 RLE 또는 polygon
    confidence: float                   # 0~1, SPEC 4절
    grade: str                          # "Open" | "Semi-Closed" | "Closed" | "Uncertain"
    truncated: bool
