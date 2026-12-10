# 🍂 컴퓨터비전 기반 배수구 개구율 분석 및 청소 우선순위 자동 판단 시스템

> 빗물받이 사진에서 배수구와 낙엽을 분할해 **개구율(막히지 않은 비율)**을 계산하고, 위치별로 지도에 표시하는 시스템

![Python](https://img.shields.io/badge/Python-3.x-blue)
![YOLO](https://img.shields.io/badge/YOLO26n--seg-Ultralytics-purple)
![OpenCV](https://img.shields.io/badge/OpenCV-Homography-red)
![FastAPI](https://img.shields.io/badge/FastAPI-Web-009688)
![Naver Maps](https://img.shields.io/badge/NAVER_Maps-API_v3-03C75A)
![License](https://img.shields.io/badge/License-MIT-green)

**팀명:** 낙엽사냥꾼 (3팀) | **학교:** 서울과학기술대학교 | **과목:** 컴퓨터 비전 | **학기:** 2026-2학기 | **담당 교수:** 나기인

---

## 📑 목차

1. [주제 개요](#-주제-개요)
2. [팀원 소개](#-팀원-소개)
3. [문제 정의 및 목표](#-문제-정의-및-목표)
4. [초기 제안서 대비 변경 사항](#-초기-제안서-대비-변경-사항)
5. [데이터셋](#-데이터셋)
6. [접근 방법](#-접근-방법)
7. [실험 및 결과](#-실험-및-결과)
8. [결론 및 기대효과](#-결론-및-기대효과)
9. [실행 방법](#️-실행-방법)
10. [참고 문헌](#-참고-문헌)

---

## 💡 주제 개요

낙엽과 이물질이 배수구 격자를 덮으면 빗물 배출이 방해되어 침수 위험이 커진다.
점검 인력은 한정되어 있고 낙엽량만으로는 막힘 정도를 판단하기 어렵기 때문에, 사진 한 장으로 **개구율(낙엽에 덮이지 않은 비율)**을 정량화하고 청소 우선순위를 자동으로 판단한다.

- **주제:** 배수구 개구율 분석 및 청소 우선순위 자동 판단
- **분야:** 인스턴스 분할(YOLO26n-seg) + 원근 보정(Homography) + 위치 기반 시각화
- **핵심 아이디어:** 배수구·낙엽 마스크를 분할하고, 배수구 네 꼭짓점으로 위에서 본 영상(BEV)으로 변환해 개구율을 계산한 뒤, GPS로 배수구별 상태를 지도에 표시한다
- **최종 출력:** 개구율(%) + 청소 필요 구역 + 막힘 등급 + 지도 위치

---

## 👥 팀원 소개

| 이름 | 학번 | 역할 | 담당 업무 |
|:---:|:---:|:---:|:---|
| [박태현](https://github.com/qkrxogus1233) | 22102415 | 팀장 | 프로젝트 총괄, `leaf_bev` (연석 검증 · 원근 보정 · 개구율 분석) |
| [양예인](https://github.com/YeinYang) | 22100135 | 팀원 | `leaf_bev` (연석 검증 · 원근 보정 · 개구율 분석) |
| [조용민](https://github.com/rpjoy) | 22100206 | 팀원 | YOLO 데이터셋 구성 · 학습 · 파인튜닝 |
| [최현수](https://github.com/Renic2) | 22100220 | 팀원 | Module Application: 후처리, GPS 보정, 네이버 지도 API 웹 서비스 |

사진 촬영과 라벨링은 팀원 전원이 진행했다.

---

## 🎯 문제 정의 및 목표

### 배경 및 동기

- **배수 기능 저하와 침수 우려:** 낙엽과 이물질이 격자를 덮으면 빗물 배출이 방해되어 침수 위험이 커진다
- **배수구 관리의 어려움:** 한정된 점검 인력으로 우선 청소할 배수구를 선별해야 한다
- **정량적 판단 기준의 필요성:** 낙엽량만으로는 막힘 정도를 판단하기 어려워 개구율 정량화가 필요하다

### 문제 정의

- **입력:** 단안 카메라로 찍은 배수구 RGB 사진 + 촬영 위치(사진 EXIF GPS 또는 촬영 중 측정한 GPS)
- **출력:** 배수구별 개구율(%), 정면화(BEV) 개구율, 청소 필요 구역(4×8 격자), 신뢰도, 막힘 등급, 지도 위치

### 목표 및 달성 수준

| 항목 | 목표 | 결과 | 달성 |
|:---|:---:|:---:|:---:|
| 배수구 검출 F1 | ≥ 0.85 | 0.909 | ✅ \* |
| 개구율 MAE | ≤ 10%p | 7.57%p | ✅ |
| 상태 판단 Accuracy | ≥ 80% | 77.4% | ❌ (2.6%p 부족) |
| 지도 기반 시각화 | 웹 서비스 | 구현 | ✅ |

\* 제안서는 bbox 기준이었고, 현재는 마스크 IoU ≥ 0.5 기준이다.
결과는 2026.12.04 새 모델(YOLO26n-seg, imgsz 800), 외곽 복원 OFF 설정 기준이다. 상태 판단 정확도는 `leaf_bev` 평가 결과이며, 웹 서비스 등급의 정확도를 검증한 값은 아니다.

---

## 🔄 초기 제안서 대비 변경 사항

핵심 목표(개구율 분석과 청소 우선순위 판단)는 유지하고, 구현·활용 방식과 팀원별 담당 업무를 변경했다.

| 구분 | 기존 Proposal | 최종 구현 |
|:---|:---|:---|
| 영상·위치 분석 | KLT 기반 다중 프레임 추적 및 상대 위치 추정 | 단일 사진 분석 및 GPS 기반 위치 파악 |
| 개구율 분석 | HSV · Morphology 기반 영역 분리 | YOLO26n-seg 마스크 중심, HSV 및 외곽 복원 비교 실험 추가 |
| 데이터·평가 | 약 500장, 통제 피복률 실험, 상대 위치 오차 5cm 목표 | 645장, 수작업 폴리곤 기준 개구율 평가 (상대 위치 실측 오차는 미검증) |
| 후처리·활용 | 영상 내 개구율 및 청소 필요 구역 표시 | 분석 결과와 위치정보를 결합한 네이버 지도 웹 서비스 |
| 담당 업무 | 조용민: 격자 정규화·KLT / 양예인: 카메라 보정·BEV·위치 보정 / 박태현: 데이터 수집·YOLO / 최현수: 개구율·평가·시스템 통합 | 조용민: YOLO / 박태현·양예인: leaf_bev / 최현수: Module Application |

카메라 내부 보정(`calibrateCamera`), KLT 다중 프레임 추적, ORB 위치 보정은 구현하지 않았다.

---

## 🗂 데이터셋

| 항목 | 내용 |
|:---|:---|
| 데이터셋 이름 | 자체 촬영 배수구 데이터셋 |
| 출처 | 팀원 직접 촬영 (거리 · 각도 · 조명 · 낙엽량을 달리해 촬영) |
| 규모 | 645장, 서로 다른 배수구 20곳 이상, 2개 클래스 (Drain / Leaf) |
| 라벨링 | Roboflow 개별 폴리곤(세그멘테이션) 라벨링, Drain / Leaf 영역을 픽셀 단위로 구분 |
| 분할 | Train / Val / Test = 70 : 20 : 10 |

---

## 🧠 접근 방법

### 전체 파이프라인

```
01 PERCEPTION   [사진] → YOLO26n-seg → 배수구(Drain) · 낙엽(Leaf) 마스크
02 ANALYSIS     연석 검증 → 4점 추출 → Homography(BEV) → 개구율 · 4×8 격자 → 청소 상태
03 APPLICATION  사각형 피팅 · 잘림 → 정면화 개구율 · 신뢰도 · 등급 → GPS로 배수구별 묶기 → 지도 표시
                (웹: 사진 업로드 / 촬영 중 GPS 보정 → 서버 분석 → 네이버 지도)
```

### ① 검출 — YOLO26n-seg

배수구(Drain)와 배수구 위 낙엽(Leaf)을 픽셀 단위 마스크로 분할한다. 위치뿐 아니라 개구율 계산에 필요한 경계까지 학습하는 것이 목적이다.

**학습 설정 (Colab, epochs 100 / batch 16 유지)**

| 설정 | 조정 전 | 조정 후 | 목적 |
|:---|:---:|:---:|:---|
| patience | 100 | 20 | 조기 종료 |
| lr0 | 0.01 | 0.005 | 수렴 안정화 |
| weight_decay | 0.0005 | 0.001 | 규제 강화 |
| imgsz | 640 | 800 | 마스크 경계 표현 |
| overlap_mask | True | False | 겹친 마스크 보존 |
| retina_masks | False | True | 추론 해상도 (추론 옵션) |

**조정 이유**

- 학습 손실은 계속 줄지만 검증 seg_loss가 후반부에 정체 → 과적합 가능성
- 학습 초반 검증 손실 변동이 큼 → 학습 안정화 필요
- Box mAP50 90.3% 대비 Mask mAP50 61.1% → 위치는 잘 찾지만 경계 분할이 약함

여러 설정을 동시에 바꿨으므로 각 설정의 기여도는 따로 검증하지 않았다.

### ② 개구율 분석 — `leaf_bev/`

| 단계 | 방법 | 코드 |
|:---|:---|:---|
| 연석 검증 | 배수구 주변 ROI에서 Canny(밝기 중앙값 기반 임계값) → HoughLinesP → 비슷한 선분 병합 → 방향 · 거리 · 각도(≤ 25°) · 연장 길이 4개 조건으로 배수구 후보 검증 | `src/curb.py` |
| 4점 추출 | 마스크 조각 외곽선 → Convex Hull → `approxPolyDP`(허용 오차를 늘려 4점 탐색, 실패 시 `minAreaRect`) | `src/homography.py` |
| 외곽 복원 (선택) | Connected Components + Dilation으로 배수구에 닿은 낙엽을 합쳐 격자 외곽 복원 | `src/opening.py` |
| 원근 보정 | 4점 대응으로 3×3 Homography → `warpPerspective`로 BEV 변환 (영상은 선형, 마스크는 최근접 보간) | `src/homography.py` |
| 낙엽 마스크 보정 | HSV 임계값(노랑 · 갈색 · 빨강) + Opening/Closing, YOLO · HSV · Union · Intersection 4가지 모드 비교 | `src/detector.py`, `src/opening.py` |
| 개구율 | `R = (1 − A_leaf / A_valid) × 100` (유효 격자 대비 낙엽 미피복률) | `src/opening.py` |
| 4 × 8 격자 분석 | 32개 칸별 낙엽 피복률 ≥ 50%면 청소 필요 칸으로 표시 | `src/opening.py` |
| 상태 판정 | 정상(≥ 70%) / 청소 권장(40~70%) / 우선 청소(< 40%) | `src/opening.py` |

### ③ 후처리 · 위치 · 웹 — `drain/`, `server/`, `web/`

`leaf_bev`의 검출 코드를 수정 없이 import해서 쓰고, 다음 기능을 추가했다.

- **기하 검증:** `minAreaRect` 사각형 피팅, 이미지 경계에 걸린(잘린) 배수구 판정
- **정면화 개구율:** 배수구 꼭짓점 4개로 Homography를 구해 정면 직사각형에서 개구율을 다시 계산
- **신뢰도:** 모델 점수(0.40) · 사각형 피팅 IoU(0.30) · 가로세로비(0.15) · 잘림 여부(0.15)의 가중 평균
- **막힘 등급** (`drain/config.py`, leaf_bev 기준과 같은 70/40%)

  | 조건 | 등급 |
  |:---|:---|
  | 개구율 ≥ 70% | Open (열림) |
  | 40% ≤ 개구율 < 70% | Semi-Closed (반쯤 막힘) |
  | 개구율 < 40% | Closed (막힘) |
  | 신뢰도 < 0.5 | Uncertain (불확실) |

- **위치 그룹화:** 하버사인 거리 8m 이내 관측을 같은 배수구로 묶고, 대표값은 가장 막힌(개구율이 가장 낮은) 관측을 쓴다
- **GPS 오차 처리:** 정확도가 30m보다 나쁘면 기록만 저장하고 지도 표시는 보류한다
- **미검출 처리 (임시 규칙):** 배수구가 검출되지 않았을 때, 근처에 등록된 배수구가 있고 낙엽이 보이면 막힘(개구율 0%), 낙엽도 없으면 판정 불가, 근처에 배수구가 없으면 기록하지 않는다
- **촬영 중 GPS 보정:** 카메라와 GPS를 동시에 시작해 셔터 시점에 가까운 측정 3~5개를 고르고, 중앙값에서 멀리 떨어진 이상치를 뺀 뒤 가중치 `w = 1 / 정확도²`로 평균한다. 사진 업로드는 EXIF GPS를 쓴다
- **웹 지도:** FastAPI 서버 + 네이버 지도 API v3에 배수구별 상태를 색으로 표시하고, 사진 업로드 · 실시간 촬영으로 등록한다

---

## 📊 실험 및 결과

### 평가 지표

- **검출:** Precision, Recall, mAP50, mAP50-95 (Box / Mask), 배수구 검출 F1 (마스크 IoU ≥ 0.5)
- **개구율:** 수작업 Roboflow 폴리곤을 BEV로 변환해 구한 기준 개구율과의 MAE (%p)
- **상태 판단:** 정상 / 청소 권장 / 우선 청소 Accuracy

### YOLO 파인튜닝 전후 (전체 클래스, %)

| 지표 | Box 조정 전 | Box 조정 후 | Mask 조정 전 | Mask 조정 후 |
|:---|:---:|:---:|:---:|:---:|
| Precision | 91.6 | 90.9 | 66.3 | 89.8 |
| Recall | 84.8 | 87.3 | 57.6 | 85.3 |
| mAP50 | 90.3 | 91.2 | 61.1 | **87.9** |
| mAP50-95 | 59.8 | 59.2 | 26.6 | 55.9 |

| 클래스별 Mask mAP50 (%) | 조정 전 | 조정 후 |
|:---|:---:|:---:|
| Drain | 45.7 | 96.8 |
| Leaf | 76.4 | 78.9 |

Box 성능은 비슷하게 유지되고, 개구율 계산에 중요한 Mask mAP50이 **+26.8%p** 개선되었다. 조정 후 검증 seg_loss는 더 낮은 수준이지만 후반부 변동은 일부 남아 있다. 수치는 평가 로그(128장, 263개 객체) 기준이다.

### 개구율 분석 (Test 62장 중 62장 성공, 2026.12.04 새 모델)

**원근 보정 효과 (라벨 마스크 기준)**

| 기준 | MAE |
|:---|:---:|
| 원본 픽셀 | 3.74%p |
| BEV | 0.06%p |

수작업 라벨 기반의 기하 처리 비교이며, 모델 성능이나 독립적인 실측 면적 검증은 아니다.

**자동 분석 결과**

| 설정 | 원본 픽셀 MAE | BEV MAE | 상태 정확도 |
|:---|:---:|:---:|:---:|
| YOLO 단독 (외곽 복원 OFF) | 8.98%p | **7.57%p** | **77.4%** |
| YOLO + 외곽 복원 ON | 9.66%p | 8.59%p | 74.2% |
| YOLO + HSV Union | 11.31%p | 10.22%p | 72.6% |
| HSV / Intersection | 약 24%p | 약 23~25%p | 48~52% |

이전 모델(Roboflow 학습, 61장 성공)의 최저 BEV MAE는 12.20%p, 상태 정확도는 72.1%였다.

### 배수구 검출 (연석 제약 효과)

| 방식 | TP | FP | FN | Precision | Recall | F1 |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| YOLO 단독 | 60 | 9 | 4 | 0.870 | 0.938 | 0.902 |
| YOLO + 연석 | 60 | 8 | 4 | 0.882 | 0.938 | **0.909** |

연석 제약으로 오탐이 9개에서 8개로 줄었고, 진짜 배수구를 잘못 제거한 경우는 0개다.

### 정성적 결과

프로그램은 원본 검출 · BEV 격자 · 칸별 피복률을 한 화면에 보여 준다. 발표 예시에서는 BEV 개구율 34.6%(원본 기준 32.7%), 청소 필요 칸 20/32로 "우선 청소" 판정이 나왔다.

<!-- 예시 결과 이미지를 넣을 자리 -->

### 분석 및 한계

- YOLO 단독(외곽 복원 OFF)이 가장 낮은 MAE를 보였다. 남은 오차의 대부분은 낙엽 분할 오류에서 나온다
- 외곽 복원(Connected Components + Dilation)은 배수구 밖 낙엽까지 합쳐 격자 외곽을 과대 추정할 수 있다. `leaf_bev/app.py` 기본값은 외곽 복원 ON이므로 최적 실험 설정과 구분해야 한다
- 실제 사진에서는 녹 · 흙과 낙엽 색이 겹쳐 HSV 보정 효과가 제한적이다
- BEV 출력 종횡비는 추정값이며, 실제 물리 면적을 측정한 것은 아니다
- 개구율은 격자 전체의 낙엽 미피복률이며, 실제 통수 면적 · 배수량이나 침수 예방 효과를 직접 측정한 값은 아니다

---

## 🏁 결론 및 기대효과

**구현 성과**

- YOLO26n-seg Mask mAP50 87.9%
- 개구율 MAE 7.57%p · 상태 정확도 77.4%
- 32개 구역 분석 · 정면화 개구율 · 신뢰도 판정
- 네이버 지도 기반 웹 서비스 구현

**기대효과**

- 점검 인력이 우선 청소할 배수구 선별 지원
- 막힘 정도의 정량적 기록 및 비교
- 지도 기반 관리 시스템을 통한 위치별 점검 지원

**향후 개선 방향:** 낙엽 분할 개선 · 원본/정면화 중 판정 기준 결정 · 신뢰도 가중치 조정 · 실제 GPS 정확도 및 배수 성능 검증

---

## ⚙️ 실행 방법

실행 방법은 두 가지다. 코드는 같고 실행 방식만 다르다.

| 방식 | 폴더 | 용도 |
|:---|:---|:---|
| 프로그램으로 바로 실행 | [`deploy/local/`](deploy/local/README.md) | PC에서 개발·시연 |
| Docker | [`deploy/docker/`](deploy/docker/README.md) | Jetson AGX Orin에서 24시간 운영, 인터넷 공개 |

### 공통 준비
```bash
git clone https://github.com/Renic2/2026_ComputerVision_TermProject.git
cd 2026_ComputerVision_TermProject
cp .env.example .env      # NAVER_CLIENT_ID 입력 (네이버 지도, 없으면 목록만 표시)
```

### 프로그램으로 실행 (PC)
```bash
pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File deploy\local\run.ps1   # Windows
bash deploy/local/run.sh                                         # Linux · macOS
```

- 브라우저: `http://127.0.0.1:8000/`
- 폰에서 쓰려면 `tailscale serve --bg 8000` (카메라·GPS는 HTTPS 필요)

### Docker로 실행 (Jetson)
```bash
docker compose -f deploy/docker/docker-compose.yml up -d --build
sudo tailscale funnel --bg 8000      # https://<기기이름>.<tailnet>.ts.net 으로 인터넷 공개
```

JetPack 버전 확인, GPU 확인, 백업 등 자세한 순서는 [deploy/docker/README.md](deploy/docker/README.md).
네이버 클라우드 콘솔의 Web 서비스 URL에 접속 주소를 등록해야 지도가 표시된다.

### 테스트
```bash
python -m unittest
```

### 디렉터리 구조
```
.
├── leaf_bev/      # YOLO 모델(weights/best.pt)과 개구율 분석 코드 (연석 · Homography · 격자), 단독 데모 app.py
├── drain/         # 후처리: 개구율 · 정면화 · 신뢰도 · 등급 · 위치 묶기
├── server/        # FastAPI 서버 (업로드 → 분석 → 저장), 보안 제한, storage/는 깃 제외
├── web/           # 메인 화면 (지도 + 사진 등록 팝업)
├── deploy/
│   ├── local/     # 프로그램으로 실행 (run.ps1, run.sh)
│   └── docker/    # Jetson용 Dockerfile, docker-compose.yml
├── tests/         # 후처리 · 위치 · 보안 단위 테스트
├── requirements.txt
└── .env.example
```

---

## 📚 참고 문헌

**영상처리 알고리즘 및 기반 연구**

1. OpenCV, *Basic Concepts of the Homography Explained with Code*, OpenCV Documentation. https://docs.opencv.org/4.x/d9/dab/tutorial_homography.html
2. OpenCV, *Canny Edge Detection*, OpenCV Documentation. https://docs.opencv.org/4.x/da/d22/tutorial_py_canny.html
3. OpenCV, *Hough Line Transform*, OpenCV Documentation. https://docs.opencv.org/4.x/d6/d10/tutorial_py_houghlines.html
4. OpenCV, *Morphological Transformations*, OpenCV Documentation. https://docs.opencv.org/4.x/d9/d61/tutorial_py_morphological_ops.html
5. J. Canny, "A Computational Approach to Edge Detection," *IEEE TPAMI*, 8(6), 1986.
6. R. O. Duda and P. E. Hart, "Use of the Hough Transformation to Detect Lines and Curves in Pictures," *Communications of the ACM*, 15(1), 1972.

**YOLO · 개발 도구 · AI 활용**

7. J. Redmon et al., "You Only Look Once: Unified, Real-Time Object Detection," *CVPR*, 2016.
8. Ultralytics, *Instance Segmentation (YOLO26)*, Official Documentation. https://docs.ultralytics.com/tasks/segment/
9. Roboflow, 데이터셋 라벨링 및 관리 도구. https://roboflow.com/
10. NAVER Cloud Platform, *NAVER Maps JavaScript API v3*. https://navermaps.github.io/maps.js.ncp/
11. OpenAI, ChatGPT, 제안서 구성 및 문장 초안 작성 보조, 2026.11.03.
12. Anthropic, Claude, 제안서 내용 보완 · 파이프라인 도식 작성 및 발표자료 검수 보조, 2026.11.05 / 2026.12.07.

---

<p align="center">컴퓨터 비전 텀프로젝트 · 2026</p>
