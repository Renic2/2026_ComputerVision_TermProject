"""drain/geo.py 단위 테스트. 실행: python -m unittest -v"""
import io
import unittest
from fractions import Fraction

import numpy as np
from PIL import Image
from PIL.TiffImagePlugin import IFDRational

from drain.geo import (UNKNOWN, find_group, haversine_m, judge_observation, read_exif_gps, read_exif_meta,
                       summarize_group)
from drain.schema import DrainResult


def jpeg_with_gps(lat, lon, acc=None, dt="2026:12:05 10:20:30") -> bytes:
    def dms(v):
        v = abs(v)
        d = int(v)
        m = int((v - d) * 60)
        s = Fraction((v - d - m / 60) * 3600).limit_denominator(10000)
        return (Fraction(d), Fraction(m), s)

    im = Image.new("RGB", (64, 48), (120, 120, 120))
    exif = Image.Exif()
    gps = {1: "N" if lat >= 0 else "S", 2: dms(lat), 3: "E" if lon >= 0 else "W", 4: dms(lon)}
    if acc is not None:
        gps[31] = IFDRational(acc)
    exif[0x8825] = gps
    exif[306] = dt
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def result(conf, ratio, grade, i=0):
    return DrainResult(drain_id=i, open_ratio=ratio, open_ratio_rectified=ratio, corners=[(0, 0)] * 4,
                       mask=np.zeros((2, 2), bool), confidence=conf, grade=grade, truncated=False)


class TestExif(unittest.TestCase):
    def test_reads_gps(self):
        lat, lon = read_exif_gps(jpeg_with_gps(37.625123, 127.077345))
        self.assertAlmostEqual(lat, 37.625123, places=5)
        self.assertAlmostEqual(lon, 127.077345, places=5)

    def test_south_west(self):
        lat, lon = read_exif_gps(jpeg_with_gps(-33.8688, -70.6693))
        self.assertLess(lat, 0)
        self.assertLess(lon, 0)

    def test_meta(self):
        m = read_exif_meta(jpeg_with_gps(37.5, 127.0, acc=12))
        self.assertAlmostEqual(m["accuracy_m"], 12)
        self.assertEqual(m["taken_at"], "2026-12-05T10:20:30")

    def test_status_ok(self):
        self.assertEqual(read_exif_meta(jpeg_with_gps(37.5, 127.0))["gps_status"], "ok")

    def test_zeroed_like_android_redaction(self):
        """안드로이드가 위치를 지운 사진: GPS 태그는 남고 값이 0 또는 0/0"""
        for zero in (IFDRational(0, 1), IFDRational(0, 0)):
            with self.subTest(zero=zero):
                im = Image.new("RGB", (16, 16))
                exif = Image.Exif()
                exif[0x8825] = {1: "N", 2: (zero, zero, zero), 3: "E", 4: (zero, zero, zero)}
                buf = io.BytesIO()
                im.save(buf, "JPEG", exif=exif)
                m = read_exif_meta(buf.getvalue())
                self.assertEqual(m["gps_status"], "zeroed")
                self.assertIsNone(m["lat"])

    def test_no_gps(self):
        buf = io.BytesIO()
        Image.new("RGB", (8, 8)).save(buf, "JPEG")
        self.assertIsNone(read_exif_gps(buf.getvalue()))
        self.assertEqual(read_exif_meta(buf.getvalue())["gps_status"], "missing")
        self.assertIsNone(read_exif_gps(b"not an image"))


class TestGrouping(unittest.TestCase):
    def test_haversine(self):
        # 위도 0.0001도 ≈ 11.1m
        self.assertAlmostEqual(haversine_m(37.0, 127.0, 37.0001, 127.0), 11.1, delta=0.2)

    def test_find_group_radius(self):
        groups = [dict(id=1, lat=37.0, lon=127.0), dict(id=2, lat=37.001, lon=127.0)]
        self.assertEqual(find_group(groups, 37.00005, 127.0)["id"], 1)     # 약 5.6m
        self.assertIsNone(find_group(groups, 37.0002, 127.0))               # 약 22m

    def test_summarize_min_open_ratio(self):
        obs = [dict(lat=37.0, lon=127.0, open_ratio=0.8, grade="Open", confidence=0.9),
               dict(lat=37.0001, lon=127.0, open_ratio=0.2, grade="Closed", confidence=0.7),
               dict(lat=37.0, lon=127.0001, open_ratio=0.9, grade="Uncertain", confidence=0.3)]
        s = summarize_group(obs)
        self.assertAlmostEqual(s["open_ratio"], 0.2)
        self.assertEqual(s["grade"], "Closed")
        self.assertEqual(s["n_obs"], 3)
        self.assertAlmostEqual(s["lat"], 37.0000333, places=6)

    def test_summarize_undetermined(self):
        self.assertEqual(summarize_group([dict(lat=1, lon=1, open_ratio=None, grade=UNKNOWN, confidence=None)])["grade"],
                         UNKNOWN)
        self.assertEqual(summarize_group([dict(lat=1, lon=1, open_ratio=0.5, grade="Uncertain", confidence=0.2)])["grade"],
                         "Uncertain")


class TestJudge(unittest.TestCase):
    def test_detected_picks_most_confident(self):
        o = judge_observation([result(0.6, 0.9, "Open", 0), result(0.8, 0.1, "Closed", 1)], True, False)
        self.assertEqual((o["drain_id"], o["grade"]), (1, "Closed"))

    def test_detected_low_conf_stays_uncertain(self):
        self.assertEqual(judge_observation([result(0.3, 0.9, "Uncertain")], False, False)["grade"], "Uncertain")

    def test_not_detected_rules(self):
        self.assertIsNone(judge_observation([], True, False))
        o = judge_observation([], True, True)
        self.assertEqual((o["grade"], o["open_ratio"]), ("Closed", 0.0))
        self.assertEqual(judge_observation([], False, True)["grade"], UNKNOWN)


if __name__ == "__main__":
    unittest.main()
