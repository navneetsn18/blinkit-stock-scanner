import asyncio
import time
import random
import logging
from enum import Enum
from config import settings

logger = logging.getLogger(__name__)

class BreakerState(str, Enum):
    CLOSED = "closed"      # Normal
    OPEN = "open"          # Paused after repeated failures
    HALF_OPEN = "half_open"  # Trying one request

class RateLimiter:
    """Token bucket rate limiter with circuit breaker."""

    def __init__(
        self,
        max_requests_per_minute: int = None,
        min_delay_seconds: float = None,
        max_delay_seconds: float = None,
    ):
        self._max_rpm = max_requests_per_minute or settings.max_requests_per_minute
        self._min_delay = min_delay_seconds if min_delay_seconds is not None else settings.min_delay_seconds
        self._max_delay = max_delay_seconds if max_delay_seconds is not None else settings.max_delay_seconds
        if self._max_delay < self._min_delay:
            self._max_delay = self._min_delay

        self._tokens = self._max_rpm
        self._max_tokens = self._max_rpm
        self._refill_rate = self._max_rpm / 60.0
        self._last_refill = time.monotonic()
        self._lock = asyncio.Lock()

        # Circuit breaker
        self.breaker_state = BreakerState.CLOSED
        self._consecutive_failures = 0
        self._failure_threshold = 3
        self._cooldown_seconds = 300  # 5 minutes base
        self._cooldown_multiplier = 1
        self._open_since = 0.0

    def _refill(self):
        now = time.monotonic()
        elapsed = now - self._last_refill
        new_tokens = elapsed * self._refill_rate
        self._tokens = min(self._max_tokens, self._tokens + new_tokens)
        self._last_refill = now

    async def acquire(self):
        """Wait until a token is available. Respects circuit breaker."""
        while True:
            await self._check_breaker()
            async with self._lock:
                self._refill()
                if self._tokens >= 1:
                    self._tokens -= 1
                    break
            await asyncio.sleep(0.1)
        
        # Add human-like jitter between requests
        delay = random.uniform(self._min_delay, self._max_delay)
        await asyncio.sleep(delay)

    async def _check_breaker(self):
        if self.breaker_state == BreakerState.CLOSED:
            return
        if self.breaker_state == BreakerState.OPEN:
            cooldown = self._cooldown_seconds * self._cooldown_multiplier
            elapsed = time.monotonic() - self._open_since
            if elapsed >= cooldown:
                logger.info("Circuit breaker transitioning to HALF_OPEN")
                self.breaker_state = BreakerState.HALF_OPEN
            else:
                remaining = cooldown - elapsed
                logger.debug("Breaker open, waiting %.0f more seconds", remaining)
                await asyncio.sleep(min(remaining, 10))
        # HALF_OPEN: allow through, result handled by record_success/failure

    def record_success(self):
        if self.breaker_state == BreakerState.HALF_OPEN:
            logger.info("Circuit breaker closed after successful trial request")
            self.breaker_state = BreakerState.CLOSED
            self._consecutive_failures = 0
            self._cooldown_multiplier = 1

    def record_failure(self, is_rate_limit: bool = False):
        self._consecutive_failures += 1
        if is_rate_limit or self._consecutive_failures >= self._failure_threshold:
            logger.warning("Circuit breaker OPEN (failures=%d)", self._consecutive_failures)
            self.breaker_state = BreakerState.OPEN
            self._open_since = time.monotonic()
            if is_rate_limit:
                self._cooldown_multiplier = min(self._cooldown_multiplier * 2, 32)

    def get_status(self) -> dict:
        cooldown = self._cooldown_seconds * self._cooldown_multiplier
        return {
            "state": self.breaker_state,
            "consecutive_failures": self._consecutive_failures,
            "tokens_available": int(self._tokens),
            "cooldown_seconds": cooldown if self.breaker_state == BreakerState.OPEN else 0,
            "cooldown_remaining": max(0, cooldown - (time.monotonic() - self._open_since))
            if self.breaker_state == BreakerState.OPEN else 0,
        }

# Singleton
rate_limiter = RateLimiter()
