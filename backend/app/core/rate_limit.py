import threading
import time
from collections import deque
from typing import Deque, Dict, Iterable, Tuple


class FailureLimiter:
    """Sliding-window limiter for failed attempts (e.g. wrong passwords) per key.

    State is per process, which is enough to stop a single client hammering one worker and to cap the
    database work an unauthenticated caller can trigger; put a gateway/WAF rule in front for a hard global limit.
    """

    def __init__(self, max_failures: int = 8, window_seconds: float = 900.0, max_keys: int = 10000):
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._failures: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> Deque[float]:
        events = self._failures.get(key)
        if events is None:
            return deque()
        while events and now - events[0] > self.window_seconds:
            events.popleft()
        if not events:
            self._failures.pop(key, None)
        return events

    def _evict_if_full(self, now: float) -> None:
        if len(self._failures) < self.max_keys:
            return
        # Prune expired keys first so active lockouts are not wiped by key-flooding.
        for existing_key in list(self._failures.keys()):
            self._prune(existing_key, now)
        while len(self._failures) >= self.max_keys:
            oldest_key = next(iter(self._failures))
            self._failures.pop(oldest_key, None)

    def retry_after(self, key: str) -> int:
        """Seconds the caller must wait, or 0 when the attempt is allowed."""
        now = time.time()
        with self._lock:
            events = self._prune(key, now)
            if len(events) < self.max_failures:
                return 0
            return max(1, int(self.window_seconds - (now - events[0])))

    def record_failure(self, key: str) -> None:
        now = time.time()
        with self._lock:
            if key not in self._failures:
                self._evict_if_full(now)
            events = self._failures.setdefault(key, deque())
            events.append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


class LoginRateLimiter:
    """Multi-tier login rate limiter that isolates users sharing an IP/proxy while
    blocking brute-force, password-spraying, and distributed credential attacks.

    Tiers:
    1. (IP + account) pair: strict limit (default 6 / 15m). Stops targeted guessing from one
       source without affecting any other user on the same IP or locking out the account globally.
    2. IP-only: high limit (default 60 / 15m, skipped when IP is unknown). Stops automated
       password spraying across many accounts from one IP without impacting shared office/NAT IPs.
    3. Account-only: medium-high limit (default 25 / 15m). Caps distributed brute-force attacks
       from rotating IPs while avoiding casual self/remote lockouts.
    """

    def __init__(
        self,
        pair_max_failures: int = 6,
        ip_max_failures: int = 60,
        account_max_failures: int = 25,
        window_seconds: float = 900.0,
    ):
        self.pair_limiter = FailureLimiter(max_failures=pair_max_failures, window_seconds=window_seconds)
        self.ip_limiter = FailureLimiter(max_failures=ip_max_failures, window_seconds=window_seconds)
        self.account_limiter = FailureLimiter(max_failures=account_max_failures, window_seconds=window_seconds)

    @staticmethod
    def _normalize(ip: str, identifier: str) -> Tuple[str, str]:
        norm_ip = (ip or "unknown").strip() or "unknown"
        norm_id = (identifier or "").lower().strip()
        return norm_ip, norm_id

    def _tier_keys(self, ip: str, identifier: str) -> Iterable[Tuple[FailureLimiter, str]]:
        norm_ip, norm_id = self._normalize(ip, identifier)
        if norm_id:
            yield self.pair_limiter, f"pair:{norm_ip}:{norm_id}"
            yield self.account_limiter, f"id:{norm_id}"
        if norm_ip != "unknown":
            yield self.ip_limiter, f"ip:{norm_ip}"

    def retry_after(self, ip: str, identifier: str) -> int:
        """Return max seconds the caller must wait across all applicable tiers, or 0 if allowed."""
        return max((limiter.retry_after(key) for limiter, key in self._tier_keys(ip, identifier)), default=0)

    def record_failure(self, ip: str, identifier: str) -> None:
        for limiter, key in self._tier_keys(ip, identifier):
            limiter.record_failure(key)

    def clear(self) -> None:
        """Forget every counter (tests, or an operator unblocking everyone)."""
        for limiter in (self.pair_limiter, self.ip_limiter, self.account_limiter):
            with limiter._lock:
                limiter._failures.clear()

    def reset(self, ip: str, identifier: str) -> None:
        """Clear pair and account counters on successful sign-in; keep IP spray history intact."""
        norm_ip, norm_id = self._normalize(ip, identifier)
        if norm_id:
            self.pair_limiter.reset(f"pair:{norm_ip}:{norm_id}")
            self.account_limiter.reset(f"id:{norm_id}")


login_limiter = LoginRateLimiter()
