"""drain/ 후처리 단위 테스트 (가짜 마스크로 개구율·코너 순서 검증). 실행: python -m unittest -v"""
import unittest

import cv2
import numpy as np

from drain import config as C
from drain.detect import Detection
from drain.postprocess import (aspect_ratio, confidence, fit_rectangle, fit_score, grade, is_truncated,
                               open_ratio, order_corners, postprocess)
from drain.rectify import quad_corners, rectified_open_ratio

H, W = 480, 640


def rect_mask(x0, y0, x1, y1, shape=(H, W)):
    """[x0, x1) × [y0, y1) 를 255로 채운 uint8 마스크 (leaf_bev 형식)."""
    m = np.zeros(shape, np.uint8)
    m[y0:y1, x0:x1] = 255
    return m


def rotated_rect_mask(center, size, angle_deg, shape=(H, W)):
    m = np.zeros(shape, np.uint8)
    box = cv2.boxPoints((center, size, angle_deg))
    cv2.fillPoly(m, [np.round(box).astype(np.int32)], 255)
    return m


class TestOpenRatio(unittest.TestCase):
    def test_half_covered(self):
        d = rect_mask(100, 100, 300, 200)
        leaf = rect_mask(100, 100, 200, 200)
        self.assertAlmostEqual(open_ratio(d, leaf), 0.5)

    def test_leaf_outside_drain_ignored(self):
        d = rect_mask(100, 100, 300, 200)
        leaf = rect_mask(400, 300, 500, 400)
        self.assertAlmostEqual(open_ratio(d, leaf), 1.0)

    def test_fully_covered_and_no_leaf(self):
        d = rect_mask(100, 100, 300, 200)
        self.assertAlmostEqual(open_ratio(d, rect_mask(0, 0, W, H)), 0.0)
        self.assertAlmostEqual(open_ratio(d, None), 1.0)

    def test_bool_and_uint8_same(self):
        d = rect_mask(100, 100, 300, 200)
        leaf = rect_mask(150, 100, 300, 200)
        self.assertAlmostEqual(open_ratio(d, leaf), open_ratio(d > 0, leaf > 0))

    def test_empty_drain_raises(self):
        with self.assertRaises(ValueError):
            open_ratio(np.zeros((H, W), np.uint8), None)


class TestCorners(unittest.TestCase):
    def assertOrder(self, corners):
        """좌하 → 우하 → 우상 → 좌상: 화면상 반시계(이미지 좌표 부호 면적 < 0), 시작점이 y-x 최대."""
        p = np.asarray(corners)
        x, y = p[:, 0], p[:, 1]
        signed = 0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)
        self.assertLess(signed, 0, "화면상 반시계 방향이어야 함")
        self.assertEqual(int(np.argmax(y - x)), 0, "첫 점이 좌하여야 함")

    def test_axis_aligned_order(self):
        c = fit_rectangle(rect_mask(100, 100, 301, 201))
        bl, br, tr, tl = c
        self.assertEqual((round(bl[0]), round(bl[1])), (100, 200))
        self.assertEqual((round(br[0]), round(br[1])), (300, 200))
        self.assertEqual((round(tr[0]), round(tr[1])), (300, 100))
        self.assertEqual((round(tl[0]), round(tl[1])), (100, 100))

    def test_order_from_shuffled_points(self):
        pts = [(300, 100), (100, 200), (100, 100), (300, 200)]
        self.assertEqual(order_corners(pts), [(100, 200), (300, 200), (300, 100), (100, 100)])

    def test_rotated_order(self):
        for ang in (-35, -20, -5, 10, 25, 40):
            with self.subTest(angle=ang):
                self.assertOrder(fit_rectangle(rotated_rect_mask((320, 240), (240, 90), ang)))

    def test_fragmented_mask_uses_all_pieces(self):
        m = rect_mask(100, 100, 180, 200) | rect_mask(220, 100, 301, 201)   # 낙엽에 끊긴 격자
        bl, br, tr, tl = fit_rectangle(m)
        self.assertAlmostEqual(bl[0], 100, delta=1)
        self.assertAlmostEqual(br[0], 300, delta=1)

    def test_empty_mask_raises(self):
        with self.assertRaises(ValueError):
            fit_rectangle(np.zeros((H, W), np.uint8))


class TestTruncated(unittest.TestCase):
    def test_touching_edges(self):
        self.assertTrue(is_truncated(rect_mask(0, 100, 50, 200)))
        self.assertTrue(is_truncated(rect_mask(100, 100, W, 200)))
        self.assertTrue(is_truncated(rect_mask(100, H - 1, 200, H)))

    def test_within_margin(self):
        m = C.TRUNCATED_MARGIN_PX
        self.assertTrue(is_truncated(rect_mask(m - 1, 100, 50, 200)))
        self.assertFalse(is_truncated(rect_mask(m, 100, 50, 200)))

    def test_inside(self):
        self.assertFalse(is_truncated(rect_mask(100, 100, 300, 200)))


class TestConfidenceAndGrade(unittest.TestCase):
    def test_fit_score_perfect_rect(self):
        m = rect_mask(100, 100, 301, 201)
        self.assertGreater(fit_score(m, fit_rectangle(m)), 0.98)

    def test_fit_score_triangle_low(self):
        m = np.zeros((H, W), np.uint8)
        cv2.fillPoly(m, [np.int32([[100, 300], [400, 300], [100, 100]])], 255)
        self.assertLess(fit_score(m, fit_rectangle(m)), 0.7)

    def test_aspect(self):
        self.assertAlmostEqual(aspect_ratio([(0, 100), (300, 100), (300, 0), (0, 0)]), 3.0)

    def test_confidence_weights(self):
        self.assertAlmostEqual(confidence(1.0, 1.0, 2.0, False), 1.0)
        total = C.W_MODEL + C.W_FIT + C.W_ASPECT + C.W_TRUNC
        self.assertAlmostEqual(confidence(1.0, 1.0, 2.0, True), 1.0 - C.W_TRUNC / total)
        self.assertAlmostEqual(confidence(1.0, 1.0, 10.0, False), 1.0 - C.W_ASPECT / total)

    def test_grade_boundaries(self):
        self.assertEqual(grade(C.GRADE_OPEN, 0.9), "Open")
        self.assertEqual(grade(C.GRADE_OPEN - 1e-6, 0.9), "Semi-Closed")
        self.assertEqual(grade(C.GRADE_CLOSED, 0.9), "Semi-Closed")
        self.assertEqual(grade(C.GRADE_CLOSED - 1e-6, 0.9), "Closed")
        self.assertEqual(grade(0.9, C.CONF_UNCERTAIN - 1e-6), "Uncertain")
        self.assertEqual(grade(0.9, C.CONF_UNCERTAIN), "Open")
        self.assertEqual(grade(None, 0.9), "Uncertain")


class TestRectify(unittest.TestCase):
    def _perspective_scene(self):
        """위에서 본 400×200 격자의 '먼 쪽(위) 절반'을 낙엽이 덮은 장면을 사다리꼴로 원근 변환."""
        gw, gh = 400, 200
        top_leaf = np.zeros((gh, gw), np.uint8)
        top_leaf[: gh // 2] = 255                                     # 정답 개구율 0.5
        quad = np.float32([[170, 400], [470, 400], [400, 200], [240, 200]])   # 좌하, 우하, 우상, 좌상
        src = np.float32([[0, gh - 1], [gw - 1, gh - 1], [gw - 1, 0], [0, 0]])
        Hm = cv2.getPerspectiveTransform(src, quad)
        drain = cv2.warpPerspective(np.full((gh, gw), 255, np.uint8), Hm, (W, H), flags=cv2.INTER_NEAREST)
        leaf = cv2.warpPerspective(top_leaf, Hm, (W, H), flags=cv2.INTER_NEAREST)
        return drain, leaf, [tuple(map(float, p)) for p in quad]

    def test_true_quad_corrects_perspective(self):
        drain, leaf, quad = self._perspective_scene()
        raw = open_ratio(drain, leaf)
        rect = rectified_open_ratio(drain, leaf, quad)
        self.assertGreater(raw, 0.55)                 # 먼 쪽이 작게 찍혀 개구율이 과대평가됨
        self.assertAlmostEqual(rect, 0.5, delta=0.02)

    def test_min_area_rect_corners_do_not_correct_perspective(self):
        """SPEC대로 minAreaRect 코너를 쓰면 직사각형→직사각형(회전)이라 원근 보정 효과가 거의 없다."""
        drain, leaf, _ = self._perspective_scene()
        raw = open_ratio(drain, leaf)
        rect = rectified_open_ratio(drain, leaf, fit_rectangle(drain))
        self.assertAlmostEqual(rect, raw, delta=0.02)

    def test_quad_corners_find_trapezoid(self):
        drain, _, quad = self._perspective_scene()
        q, method = quad_corners(drain)
        self.assertEqual(method, "approxPolyDP")
        np.testing.assert_allclose(np.asarray(q), np.asarray(quad), atol=3)

    def test_postprocess_corrects_perspective(self):
        """postprocess 전체 경로: corners는 minAreaRect(SPEC), rectified는 실제 사다리꼴로 보정."""
        drain, leaf, _ = self._perspective_scene()
        r = postprocess(Detection(drains=[drain], drain_confs=[0.9], leaf_mask=leaf))[0]
        self.assertGreater(r.open_ratio, 0.55)
        self.assertAlmostEqual(r.open_ratio_rectified, 0.5, delta=0.02)
        self.assertEqual(r.corners, fit_rectangle(drain))

    def test_quad_corners_empty(self):
        self.assertEqual(quad_corners(np.zeros((H, W), np.uint8)), (None, "fail"))


class TestPostprocess(unittest.TestCase):
    def test_from_leaf_bev_detection(self):
        d0 = rect_mask(100, 100, 301, 201)                 # 정상
        d1 = rect_mask(0, 300, 200, 360)                   # 왼쪽 경계에 잘림
        empty = np.zeros((H, W), np.uint8)
        leaf = rect_mask(100, 100, 181, 201)               # d0의 약 40% 덮음
        det = Detection(drains=[d0, d1, empty], drain_confs=[0.9, 0.8, 0.7], leaf_mask=leaf, source="yolo")
        res = postprocess(det)
        self.assertEqual([r.drain_id for r in res], [0, 1])

        r0 = res[0]
        self.assertAlmostEqual(r0.open_ratio, 1 - 81 / 201, places=3)
        self.assertAlmostEqual(r0.open_ratio_rectified, r0.open_ratio, delta=0.02)
        self.assertEqual(r0.grade, "Semi-Closed")
        self.assertFalse(r0.truncated)
        self.assertEqual(r0.mask.dtype, bool)
        self.assertEqual(len(r0.corners), 4)

        r1 = res[1]
        self.assertTrue(r1.truncated)
        self.assertIsNone(r1.open_ratio)
        self.assertIsNone(r1.open_ratio_rectified)
        self.assertEqual(r1.grade, "Uncertain")

    def test_no_leaf_mask(self):
        det = Detection(drains=[rect_mask(100, 100, 301, 201)], drain_confs=[0.9], leaf_mask=None)
        r = postprocess(det)[0]
        self.assertAlmostEqual(r.open_ratio, 1.0)
        self.assertEqual(r.grade, "Open")


if __name__ == "__main__":
    unittest.main()
