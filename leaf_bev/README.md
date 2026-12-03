# 배수구 개구율 분석 (낙엽사냥꾼 · Computer Vision Term Project)

사진 한 장 → **YOLO-seg(drain, leaf)** → **격자 4꼭짓점** → **Homography로 위에서 본 영상(BEV)** → **개구율·칸별 낙엽 밀집도** → **정상 / 청소 권장 / 우선 청소** 표시

```
사진 ─▶ ① YOLO-seg ──▶ drain 마스크 ─▶ ①' 연석 제약(Canny·HoughLinesP) ─▶ ② 꼭짓점(findContours·convexHull·approxPolyDP)
             │                                   │
             └────▶ leaf 마스크 ─▶ ③ HSV 보정      ▼
                                   │      findHomography ─▶ warpPerspective (BEV)
                                   └──────────────────────▶ ④ countNonZero → 개구율, 칸별 피복률
                                                            ⑤ 70/40% 기준 상태 판정 → 화면 표시
```

## 1. 설치 (VS Code)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   /  mac: source .venv/bin/activate
pip install -r requirements.txt
```
VS Code에서 폴더 열기 → Python 인터프리터를 `.venv`로 선택 → **실행 및 디버그(Ctrl+Shift+D)** 에서 `① 데모 실행` 선택 후 F5.

## 2. 모델 넣기

`weights/best.pt` 에 **YOLO-seg 가중치**를 넣는다. 클래스 이름은 `drain`, `leaf`(대소문자 무관)여야 한다.

- Roboflow에서 가중치(.pt)를 내려받을 수 있으면 그대로 사용
- 내려받을 수 없으면 데이터셋을 **YOLOv8 / YOLO11 형식으로 Export** → Colab 등에서 학습:
  `yolo segment train data=data.yaml model=yolo11n-seg.pt imgsz=640 epochs=100`
  → `runs/segment/train/weights/best.pt` 를 `weights/` 로 복사

- 현재 모델(2026.12.04 교체): Colab에서 `yolo26n-seg.pt`, `imgsz=800`, `epochs=100`으로 학습 (데이터셋 drain-leaf-seg v1, 분할 동일)
- 입력 크기 `--imgsz`는 생략하면 **모델 파일에 저장된 학습 크기**를 자동으로 쓴다 (`src/detector.py`)

모델이 없거나 ultralytics가 없으면 자동으로 **HSV 모드**로 동작한다(낙엽=색 분할, 배수구=`m` 키로 4점 클릭).

## 3. 실행

```bash
python app.py                                   # 사진 선택 창
python app.py --image 사진.jpg --refine intersect
python app.py --aspect 1.25                     # 격자 실측 가로/세로 비를 알면 지정 (예: 500x400mm)
```

| 키 | 기능 |
|---|---|
| `o` | 다른 사진 열기 |
| `m` | 격자 꼭짓점 4점 직접 클릭 (수업 `perspective_correction.py` 방식) |
| `a` | 자동 꼭짓점으로 복귀 |
| `n` | 사진에 배수구가 여러 개일 때 다음 배수구 |
| `f` | 낙엽 마스크 모드 변경 `yolo → hsv → union → intersect` |
| `c` | 연석 직선 제약 켜기/끄기 (노란 선=연석 후보, 회색=제거된 배수구) |
| `g` | 낙엽으로 격자 외곽 복원 켜기/끄기 |
| `s` | `results/`에 결과 화면·BEV·JSON 저장 |
| `q`/`ESC` | 종료 |

## 4. 개구율 정의

**개구율(%) = 낙엽에 덮이지 않은 격자 면적 ÷ 전체 격자 면적 × 100**

- **BEV에서 계산(제안 방법)**: 격자가 정면 직사각형으로 펴지므로 픽셀 비율 = 실제 면적 비율
- **원본 픽셀에서 계산(baseline)**: 가까운 쪽 낙엽은 크게, 먼 쪽 낙엽은 작게 세어져 왜곡됨
  → 같은 격자 다각형을 쓰므로 두 값의 차이는 **원근 보정 효과만** 반영
- 판정 기준(제안서 초기안): ≥70% 정상, 40~70% 청소 권장, <40% 우선 청소 (`src/opening.py` `Config`에서 변경)
- 격자를 4×8칸(`--grid`)으로 나눠 칸별 피복률 50% 이상이면 "청소 필요 칸"으로 빨갛게 표시

## 5. 기술적 문제와 해결 (발표용)

| 문제 | 해결 | 코드 |
|---|---|---|
| Hough 연석 직선이 실제 경계보다 기울어짐 (각도 양자화, 선분 끝점만으로 fit) | 직선 주변 띠 안의 엣지 점(축소 영상 Canny, Sobel 방향 필터, 짧은 조각 제거)으로 `cv.fitLine(DIST_HUBER)` 재적합, 띠 폭을 줄이며 3회 반복 | `refine_line` |
| YOLO 오탐 (맨홀, 점자블록, 환기구 철망) | 배수구 **오른쪽**에 가깝고 대략 나란하며 더 길게 이어지는 연석 직선(`Canny`+`HoughLinesP`)이 있을 때만 통과 | `src/curb.py` |
| 사진 전체 직선 중 차선·횡단보도가 연석 후보를 차지 | 배수구 주변 ROI에서만 탐색 + 오른쪽 조건 | `check_drain` |
| 원근 때문에 사진상 '긴 변'이 실제 긴 변과 다름 | 네 변 중 어느 변이든 나란하면 인정 (허용 25°) | `check_drain` |
| 격자가 45° 가까이 기울면 꼭짓점 순서가 깨짐 | x+y 정렬 대신 무게중심 기준 각도 정렬 | `order_corners` |
| 원근 때문에 면적 비율 왜곡 | 격자 4꼭짓점 Homography → BEV에서 면적 계산 | `homography.py` |
| 낙엽이 격자를 덮으면 YOLO drain 마스크가 조각남 | 모든 조각을 모아 `convexHull` → `approxPolyDP` 4점, 실패 시 `minAreaRect` | `corners_from_mask` |
| 낙엽이 격자 **가장자리**를 덮으면 꼭짓점이 안쪽으로 밀림 | 배수구에 닿은 낙엽 덩어리를 격자 영역에 합쳐 외곽 복원 | `extend_drain_with_leaves` |
| YOLO 마스크가 뭉툭하게 퍼짐 / 작은 낙엽 놓침 | HSV 색 분할로 보정 (`intersect`=깎기, `union`=추가) | `refine_leaf_mask` |
| 자동 검출 실패 | 마우스 4점 수동 지정 | `pick_corners_manually` |

## 6. 평가

### 6-1. 개구율 (원본 픽셀 vs BEV)

```bash
# 실제 사진: data/test/ 에 사진 + gt.csv(filename,gt_open_ratio)
python evaluate.py --images data/test --gt data/test/gt.csv
# 라벨 마스크로 기하 부분만 평가: masks/<이름>_drain.png, <이름>_leaf.png
python evaluate.py --images data/test --gt data/test/gt.csv --masks data/test/masks
```
출력: 설정별 **원본 기준 MAE vs BEV MAE**, 상태 판정 정확도 → 제안서 3.2 비교 실험 표에 그대로 사용.

### 6-2. 배수구 검출 비교 (YOLO 단독 vs YOLO + 연석 제약)

Roboflow에서 데이터셋을 **YOLO segmentation 형식으로 Export** → `datasets/drain-leaf-seg/`에 풀기
```bash
python evaluate_detection.py --data datasets/drain-leaf-seg --split test
python evaluate_detection.py --data datasets/drain-leaf-seg --split test --negatives data/negatives --vis
```
- 출력: TP/FP/FN, Precision, Recall, F1, 사진당 오탐 수, **연석 제약이 잘못 버린 진짜 배수구 수**
- `--negatives`: 배수구가 **없는** 헷갈리는 사진(맨홀, 점자블록, 환기구 철망) 폴더. 연석 제약 효과는 이 사진들에서 드러남
- `--vis`: 연석 제약 때문에 결과가 달라진 사진을 `results/det_vis/`에 저장 (초록=정답, 파랑=통과, 회색=제거, 노랑=연석)
- 연석 판단 (`src/curb.py` `CurbConfig`): 배수구마다 **주변 ROI에서만** Hough 직선을 찾아, 아래를 모두 만족하는 직선이 있으면 통과
  - **오른쪽**에 있음 (우측 통행 로봇 기준, `side="right" | "left" | "any"`)
  - 배수구 중심~직선 거리 ≤ 긴 변 × 1.0
  - 배수구 **네 변 중 하나**와 각도 차 ≤ 25° (원근 변환은 평행성을 보존하지 않으므로 근사)
  - 직선이 배수구 양 끝보다 더 길게 이어짐 (배수구 철제 테두리를 연석으로 착각 방지)
- 사진 전체에서 가장 긴 직선을 고르는 방식은 차선·횡단보도에 후보를 뺏겨서 폐기 (실패 사례로 발표 가능)

### 6-3. 합성 데이터 검증 결과

**개구율** (`tools/make_synthetic.py`, 30장, 정답 개구율 알고 있음):

| 설정 | 원본 기준 MAE | BEV MAE | 상태 정확도(BEV) |
|---|---|---|---|
| 정확한 마스크, yolo | 6.85%p | **0.04%p** | 100% |
| YOLO 흉내 마스크, yolo (외곽 복원 X) | 11.29%p | 8.53%p | 70.0% |
| YOLO 흉내 마스크, yolo (외곽 복원 O) | 8.50%p | 5.84%p | 73.3% |
| YOLO 흉내 마스크, intersect (외곽 복원 O) | 7.21%p | **3.12%p** | 100% |

> 합성 낙엽은 색이 선명해서 HSV가 유리하게 나온다. 실제 사진(그림자, 갈색 흙, 젖은 낙엽)에서는 반드시 다시 측정할 것.

### 6-4. 실제 사진 결과 (Roboflow test 62장, 2026.12.04 새 모델 기준)

정답 개구율은 Roboflow 수동 라벨(drain 4꼭짓점 + leaf 폴리곤)로 BEV에서 계산했다.
```bash
python tools/make_gt_from_labels.py --data datasets/drain-leaf-seg --split test   # → test/gt.csv, test/masks/
python evaluate.py --images datasets/drain-leaf-seg/test/images --gt datasets/drain-leaf-seg/test/gt.csv
python evaluate_detection.py --data datasets/drain-leaf-seg --split test
```
- 제외 2장: IMG_3154(drain 라벨 없음), IMG_2924(배수구 2개). 정답 분포: 정상 20, 청소 권장 23, 우선 청소 19장

**개구율 (YOLO 자동)** — 새 모델(yolo26n-seg, 800) vs 예전 모델(Roboflow yolo26s-seg, 640)

| 설정 | 새: 원본 기준 MAE | 새: BEV MAE | 새: 상태 정확도(BEV) | 예전: BEV MAE | 예전: 상태 정확도(BEV) |
|---|---|---|---|---|---|
| yolo (외곽 복원 X) | 8.98%p | **7.57%p** | **77.4%** | 12.20%p | 72.1% |
| yolo (외곽 복원 O) | 9.66%p | 8.59%p | 74.2% | 12.65%p | 63.9% |
| union | 11.31%p | 10.22%p | 72.6% | 12.24%p | 72.1% |
| hsv / intersect | 약 24%p | 약 23~25%p | 48~52% | 약 25%p | 43~49% |

- 새 모델은 62장 모두 검출 (예전 모델은 1장 검출 실패 → 61장 평가). 최적 설정 BEV MAE 12.20 → **7.57%p**.
- 원근 보정 효과만 보면(라벨 마스크 사용) 원본 기준 MAE 3.74%p → BEV 0.06%p. 실제 사진의 원근 왜곡은 평균 약 3~4%p, 최대 17%p 정도다.
- YOLO를 쓰면 오차의 대부분(예전 모델 약 12%p, 새 모델 약 7.5%p)은 **낙엽 분할 오류**에서 나온다. 예전 모델의 오차 상위 사례를 보면
  ① 녹슨 갈색 격자 전체를 낙엽으로 칠함(개구율 0%로 나옴), ② 회색 마른 낙엽을 놓침(100%로 나옴), ③ 꼭짓점이 격자보다 크게 잡힘.
- 합성 데이터와 반대로 **HSV 보정(hsv/intersect)은 실제 사진에서 크게 나빠진다** (낙엽색과 녹슨 격자·흙·보도블록 색이 겹침).
- 실제 사진에서는 **외곽 복원(fill_leaf)을 끄는 쪽이 낫다** (격자 밖 낙엽까지 합쳐 격자가 커짐).

**배수구 검출 (IoU ≥ 0.5)**

| 방식 | TP | FP | FN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| YOLO 단독 (새) | 60 | 9 | 4 | 0.870 | 0.938 | 0.902 |
| YOLO + 연석 (새) | 60 | 8 | 4 | 0.882 | 0.938 | **0.909** |
| YOLO 단독/+연석 (예전) | 59 | 8 | 5 | 0.881 | 0.922 | 0.901 |

- 새 모델에서는 연석 제약이 오탐 1개를 걸렀다(평행 아님). 진짜 배수구를 잘못 버린 경우는 0개.
- 예전 모델에서는 연석 제약이 67개 검출을 **모두 통과**시켰다. 진짜 배수구를 버리지 않았지만 오탐도 하나도 거르지 못했다.
- (예전 모델) FP 8개 = 배수구 하나에 중복 검출 4, 위치 어긋남(IoU<0.5) 3, 라벨 없는 사진 1 → 맨홀 같은 '다른 물체' 오탐이 아니라서 연석 제약으로는 원래 못 거르는 유형이다.
- 연석 제약의 효과를 보이려면 배수구가 없는 헷갈리는 사진(`--negatives`)이 필요하다.
- 주의: `data/test`의 IMG_3060·3081·3137은 train, IMG_3169는 valid에 들어 있는 사진이라 성능 근거로 쓰면 안 된다. 데이터셋 export에 valid 라벨이 빠져 있다.

## 7. 한계 / 다음 단계
- 연석 경계가 낙엽에 완전히 덮이거나 밤이라 대비가 약하면 연석을 못 찾아 진짜 배수구도 제거될 수 있음 → `c`로 끄기, `evaluate_detection.py`의 "잘못 버린 진짜 배수구" 수로 확인
- 정확한 평행 검사는 바닥 BEV(카메라 보정)나 소실점 추정이 필요 (향후 개선)
- 사진 한 장 기준. 제안서의 카메라 보정(`calibrateCamera`), KLT 다중 프레임 추적, ORB 위치 보정은 미구현
- 격자 밖으로 크게 삐져나온 낙엽은 외곽 복원 시 격자를 크게 잡을 수 있음 → `m` 수동 보정 / 실패 사례로 분석
- 개구율은 "격자 전체 면적" 기준. 슬롯(구멍)만 기준으로 하려면 BEV에서 슬롯 마스크를 추가로 분리해야 함

## 8. 파일 구조
```
app.py                 데모 (화면 표시)
evaluate.py            개구율 정량 평가 (원본 vs BEV, 마스크 모드별)
evaluate_detection.py  검출 비교 실험 (YOLO 단독 vs +연석 제약)
src/detector.py        ① YOLO-seg 추론, HSV 낙엽 분할
src/curb.py            ①' 연석 직선 검출(Canny, HoughLinesP) + 배수구 거리·각도 검증
src/homography.py      ② 꼭짓점 검출, findHomography, warpPerspective, 수동 4점
src/opening.py         ③④⑤ 마스크 보정, 개구율, 칸별 피복률, 상태 판정
src/visualize.py       결과 화면 (한글 폰트 자동 탐색)
src/io_utils.py        한글 경로 이미지 입출력, 파일 선택 창
tools/make_synthetic.py  정답을 아는 합성 테스트 이미지 생성
tools/make_gt_from_labels.py  Roboflow 라벨 → 정답 개구율 gt.csv + 라벨 마스크
```

## 출처
OpenCV (Apache 2.0), Ultralytics YOLO (AGPL-3.0), 강의자료 L05 `perspective_correction.py` 참고.
코드 초안 작성에 Anthropic Claude 사용 (2026.11.30).
