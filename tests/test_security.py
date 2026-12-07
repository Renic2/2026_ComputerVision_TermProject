import unittest

from server.security import RateLimiter, client_ip


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeRequest:
    def __init__(self, headers=None, host="172.17.0.1"):
        self.headers = headers or {}
        self.client = type("C", (), {"host": host})()


class TestRateLimiter(unittest.TestCase):
    def test_per_minute_then_recovers(self):
        clock = FakeClock()
        rl = RateLimiter(per_minute=2, per_day=100, global_per_day=1000, clock=clock)
        self.assertIsNone(rl.check("a"))
        self.assertIsNone(rl.check("a"))
        self.assertIn("1분", rl.check("a"))
        self.assertIsNone(rl.check("b"))          # 다른 IP는 영향 없음
        clock.t += 61
        self.assertIsNone(rl.check("a"))

    def test_per_day(self):
        clock = FakeClock()
        rl = RateLimiter(per_minute=0, per_day=3, global_per_day=1000, clock=clock)
        for _ in range(3):
            self.assertIsNone(rl.check("a"))
        self.assertIn("이 기기", rl.check("a"))
        clock.t += 86400
        self.assertIsNone(rl.check("a"))

    def test_global_per_day(self):
        rl = RateLimiter(per_minute=0, per_day=0, global_per_day=2, clock=FakeClock())
        self.assertIsNone(rl.check("a"))
        self.assertIsNone(rl.check("b"))
        self.assertIn("전체", rl.check("c"))

    def test_refused_requests_are_not_counted(self):
        clock = FakeClock()
        rl = RateLimiter(per_minute=1, per_day=2, global_per_day=1000, clock=clock)
        self.assertIsNone(rl.check("a"))
        for _ in range(5):
            self.assertIsNotNone(rl.check("a"))   # 거절된 요청은 하루 횟수에 안 들어감
        clock.t += 61
        self.assertIsNone(rl.check("a"))

    def test_sweep_drops_idle_keys(self):
        clock = FakeClock()
        rl = RateLimiter(per_minute=5, per_day=5, global_per_day=1000, clock=clock)
        rl.check("old")
        clock.t += 86400 + 601
        rl.check("new")
        self.assertNotIn("old", rl._hits)


class TestClientIp(unittest.TestCase):
    def test_uses_last_forwarded_value_behind_proxy(self):
        req = FakeRequest({"x-forwarded-for": "6.6.6.6, 203.0.113.7"})   # 앞 값은 클라이언트가 위조 가능
        self.assertEqual(client_ip(req, trust_proxy=True), "203.0.113.7")

    def test_ignores_header_when_not_trusted(self):
        req = FakeRequest({"x-forwarded-for": "203.0.113.7"}, host="10.0.0.5")
        self.assertEqual(client_ip(req, trust_proxy=False), "10.0.0.5")

    def test_falls_back_without_header(self):
        self.assertEqual(client_ip(FakeRequest(host="10.0.0.5"), trust_proxy=True), "10.0.0.5")


if __name__ == "__main__":
    unittest.main()
