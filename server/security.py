"""공개 서비스용 안전장치: 업로드 횟수 제한, 동시 추론 제한, 클라이언트 IP 판별.

기준값은 server/main.py에서 환경 변수(.env)로 읽는다 (기본값은 임시값, 팀 확인 필요).
"""
import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    """IP별 분당·일일 횟수 + 전체 일일 횟수 제한 (메모리 안 슬라이딩 윈도).

    check(key)는 허용이면 None, 거절이면 사용자에게 보여 줄 메시지를 돌려준다.
    서버를 다시 켜면 기록은 초기화된다.
    """

    MINUTE, DAY = 60.0, 86400.0

    def __init__(self, per_minute: int, per_day: int, global_per_day: int, clock=time.monotonic):
        self.per_minute, self.per_day, self.global_per_day = per_minute, per_day, global_per_day
        self.clock = clock
        self._hits: dict[str, deque] = defaultdict(deque)
        self._all: deque = deque()
        self._lock = threading.Lock()
        self._last_sweep = clock()

    def _prune(self, q: deque, now: float):
        while q and now - q[0] >= self.DAY:
            q.popleft()

    def _sweep(self, now: float):
        """오래 안 온 IP 기록을 지워 메모리가 계속 늘지 않게 (10분마다)."""
        if now - self._last_sweep < 600:
            return
        self._last_sweep = now
        for k in [k for k, q in self._hits.items() if not q or now - q[-1] >= self.DAY]:
            del self._hits[k]

    def check(self, key: str) -> str | None:
        with self._lock:
            now = self.clock()
            self._sweep(now)
            q = self._hits[key]
            self._prune(q, now)
            self._prune(self._all, now)
            if self.global_per_day and len(self._all) >= self.global_per_day:
                return "오늘 서비스 전체 등록 한도를 넘었어요. 내일 다시 시도해 주세요."
            if self.per_day and len(q) >= self.per_day:
                return "오늘 이 기기의 등록 한도를 넘었어요. 내일 다시 시도해 주세요."
            if self.per_minute and sum(1 for t in q if now - t < self.MINUTE) >= self.per_minute:
                return "너무 자주 올리고 있어요. 1분 뒤에 다시 시도해 주세요."
            q.append(now)
            self._all.append(now)
            return None


def client_ip(request, trust_proxy: bool) -> str:
    """프록시(tailscale serve/funnel, cloudflared) 뒤에서는 X-Forwarded-For의 마지막 값이 실제 접속 IP.

    마지막 값은 바로 앞의 신뢰하는 프록시가 붙인 것이라 클라이언트가 위조할 수 없다
    (클라이언트가 보낸 값은 그 앞쪽에 남는다). 서버가 127.0.0.1에만 열려 있어야 이 가정이 맞다.
    """
    if trust_proxy:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    # 네이버 지도 인증이 Referer(출처)를 확인하므로 다른 사이트로는 출처만 보낸다
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(self), geolocation=(self), microphone=()",
}
