import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from drain import views
from server.storage import Store


def scene():
    """회색 바닥 위 비스듬한 사각 배수구 + 일부를 덮은 낙엽"""
    img = np.full((900, 1200, 3), 120, np.uint8)
    quad = np.array([[400, 350], [850, 330], [880, 560], [380, 580]], np.int32)
    drain = np.zeros(img.shape[:2], np.uint8)
    cv2.fillPoly(drain, [quad], 255)
    img[drain > 0] = (40, 40, 40)
    leaf = np.zeros_like(drain)
    cv2.circle(leaf, (500, 450), 80, 255, -1)
    img[leaf > 0] = (30, 120, 200)
    return img, drain, leaf


def decode(b):
    return cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)


class TestViews(unittest.TestCase):
    def test_make_views_all_three(self):
        img, drain, leaf = scene()
        out = views.make_views(img, drain, 0.79, leaf)
        self.assertEqual(set(out), {"photo", "seg", "bev"})
        photo, seg = decode(out["photo"]), decode(out["seg"])
        self.assertEqual(photo.shape, seg.shape)          # seg는 photo와 같은 영역
        self.assertLessEqual(max(photo.shape[:2]), views.LONG_SIDE)
        self.assertFalse(np.array_equal(photo, seg))      # 마스크가 칠해져 있어야 함
        bev = decode(out["bev"])
        self.assertLessEqual(max(bev.shape[:2]), views.LONG_SIDE)
        self.assertGreater(bev.shape[1], bev.shape[0])    # 가로로 통일된 격자

    def test_empty_mask(self):
        img, _, leaf = scene()
        empty = np.zeros(img.shape[:2], np.uint8)
        self.assertEqual(views.make_views(img, empty, 0.5, leaf), {})

    def test_no_leaf_mask(self):
        img, drain, _ = scene()
        self.assertIn("seg", views.make_views(img, drain, 0.5, None))


class TestStoreViews(unittest.TestCase):
    def obs(self):
        return dict(detected=True, drain_id=0, grade="Open", open_ratio=0.9, open_ratio_rectified=0.9,
                    confidence=0.8, lat=37.5, lon=127.0, accuracy_m=5.0, gps_source="exif", mode="exif",
                    taken_at=None)

    def test_views_saved_and_listed(self):
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d))
            _, g = st.add_observation(self.obs(), {"photo": b"p", "seg": b"s", "bev": b"b", "evil": b"x"})
            self.assertEqual(g["views"], {"photo": f"/thumb/{g['id']}", "seg": f"/thumb/{g['id']}/seg",
                                          "bev": f"/thumb/{g['id']}/bev"})
            self.assertEqual(g["thumb"], f"/thumb/{g['id']}")
            self.assertEqual(st.thumb_path(g["id"], "seg").read_bytes(), b"s")
            self.assertIsNone(st.thumb_path(g["id"], "evil"))
            self.assertFalse((Path(d) / "thumbs" / "1_evil.jpg").exists())

    def test_without_photo_nothing_saved(self):
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d))
            _, g = st.add_observation(self.obs(), {"seg": b"s"})
            self.assertEqual(g["views"], {})
            self.assertIsNone(g["thumb"])

    def test_old_observation_without_views_field(self):
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d))
            o, g = st.add_observation(self.obs(), {"photo": b"p"})
            del st.data["observations"][0]["views"]          # 이번 변경 전에 저장된 기록
            self.assertEqual(st.results()[0]["views"], {"photo": f"/thumb/{g['id']}"})


if __name__ == "__main__":
    unittest.main()
