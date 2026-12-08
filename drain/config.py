"""후처리 상수 (docs/SPEC.md 4절). 최종값은 SPEC 11절 '확인 필요' 항목이므로 조정 시 여기만 바꾼다."""

# 이미지 경계에서 이 픽셀 수 이내에 drain 마스크가 있으면 truncated (SPEC 4-3)
TRUNCATED_MARGIN_PX = 2

# 사각형 가로세로비(긴 변 / 짧은 변) 허용 범위 (SPEC 4-4)
ASPECT_MIN = 1.5
ASPECT_MAX = 5.0

# confidence 가중치 (SPEC 4-4). 합이 1이 아니어도 가중 평균으로 정규화한다.
# 초기값: 모델 점수 비중을 높게 (2026-12-05 결정, 이후 조정)
W_MODEL = 0.40     # 모델 confidence
W_FIT = 0.30       # 사각형 피팅 점수 |mask ∩ rect| / |mask ∪ rect|
W_ASPECT = 0.15    # 가로세로비가 허용 범위 안이면 1, 아니면 0
W_TRUNC = 0.15     # truncated가 아니면 1, truncated면 0 (감점)

# 위치 (SPEC 5절, 6절)
GROUP_RADIUS_M = 8.0      # 이 반경 안의 관측은 같은 빗물받이로 묶음
ACCURACY_HOLD_M = 30.0    # GPS 정확도가 이보다 나쁘면 저장만 하고 지도 표시 보류

# 등급 (SPEC 4-5)
CONF_UNCERTAIN = 0.5   # confidence < 이 값 → "Uncertain"
# 2026-12-08 결정: leaf_bev 판정(70% / 40%)과 같게 맞춤 (이전 0.7 / 0.3)
GRADE_OPEN = 0.7       # 개구율 >= 0.7 → "Open"
GRADE_CLOSED = 0.4     # 개구율 < 0.4 → "Closed", 그 사이(0.4 ~ 0.7)는 "Semi-Closed"
