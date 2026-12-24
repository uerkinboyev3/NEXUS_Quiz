"""Foydalanuvchi uchun generation rate va concurrency nazorati."""

import asyncio
from collections import deque
from dataclasses import dataclass, field
from math import ceil
from time import monotonic

from app.core import subscription_config
from app.core.generation_guard_config import (
    PLAN_GENERATION_LIMITS,
    RATE_LIMIT_WINDOW_SECONDS,
)
from app.services.entitlement_service import get_effective_plan


async def _resolve_generation_plan(telegram_id: int) -> dict:
    """Obuna tizimi o'chiq bo'lsa, FREE siyosatini qo'llaydi."""
    if not subscription_config.SUBSCRIPTION_LIMITS_ENABLED:
        return {"plan_code": "FREE"}

    return await get_effective_plan(telegram_id)


class GenerationGuardError(Exception):
    """Generation Guard bilan bog'liq umumiy xatolik."""


class GenerationConcurrencyExceeded(GenerationGuardError):
    def __init__(self, limit: int):
        self.limit = limit
        super().__init__(
            f"Bir vaqtda maksimal {limit} ta vazifa ruxsat etiladi."
        )


class GenerationRateLimitExceeded(GenerationGuardError):
    def __init__(self, retry_after: int, limit: int):
        self.retry_after = retry_after
        self.limit = limit
        super().__init__(
            f"60 soniyada maksimal {limit} ta vazifa ruxsat etiladi."
        )


class GenerationGuardConfigurationError(GenerationGuardError):
    """Tarif uchun generation limiti sozlanmagan."""


@dataclass
class _UserState:
    started_at: deque = field(default_factory=deque)
    active_count: int = 0


class GenerationLease:
    """Bitta generation vazifasi egallagan slot."""

    def __init__(self, guard, telegram_id: int):
        self._guard = guard
        self._telegram_id = telegram_id
        self._released = False

    async def release(self):
        # Bir lease ikki marta bo'shatilmasin.
        if self._released:
            return

        self._released = True
        await self._guard._release(self._telegram_id)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        await self.release()


class GenerationGuard:
    """
    Bitta bot processi ichidagi per-user generation guard.

    Bir nechta worker/server ishlatilsa, bu mexanizm Redis
    yoki umumiy atomar storage bilan almashtirilishi kerak.
    """

    def __init__(self, plan_resolver=None, clock=None):
        self._plan_resolver = plan_resolver or _resolve_generation_plan
        self._clock = clock or monotonic
        self._lock = asyncio.Lock()
        self._users = {}
        self._next_cleanup_at = 0.0

    def _prune_user(self, state: _UserState, now: float):
        while (
            state.started_at
            and now - state.started_at[0] >= RATE_LIMIT_WINDOW_SECONDS
        ):
            state.started_at.popleft()

    def _cleanup(self, now: float):
        """Faol bo'lmagan va oynasi tugagan foydalanuvchilarni tozalaydi."""
        if now < self._next_cleanup_at:
            return

        for telegram_id, state in list(self._users.items()):
            self._prune_user(state, now)

            if state.active_count == 0 and not state.started_at:
                self._users.pop(telegram_id, None)

        self._next_cleanup_at = now + RATE_LIMIT_WINDOW_SECONDS

    async def acquire(self, telegram_id: int) -> GenerationLease:
        if (
            not isinstance(telegram_id, int)
            or isinstance(telegram_id, bool)
            or telegram_id <= 0
        ):
            raise ValueError("Telegram ID noto'g'ri.")

        plan = await self._plan_resolver(telegram_id)

        if not isinstance(plan, dict):
            raise GenerationGuardConfigurationError(
                "Foydalanuvchi tarifi aniqlanmadi."
            )

        plan_code = plan.get("plan_code")
        policy = PLAN_GENERATION_LIMITS.get(plan_code)

        if policy is None:
            raise GenerationGuardConfigurationError(
                f"{plan_code!r} tarifi uchun generation limitlari yo'q."
            )

        now = self._clock()

        async with self._lock:
            self._cleanup(now)

            state = self._users.setdefault(
                telegram_id,
                _UserState(),
            )
            self._prune_user(state, now)

            # Avval parallel vazifalar chegarasi.
            if state.active_count >= policy["max_concurrent"]:
                raise GenerationConcurrencyExceeded(
                    policy["max_concurrent"]
                )

            # Keyin 60 soniyalik rate limit.
            max_starts = policy["max_starts_per_window"]

            if len(state.started_at) >= max_starts:
                elapsed = now - state.started_at[0]
                retry_after = max(
                    1,
                    ceil(RATE_LIMIT_WINDOW_SECONDS - elapsed),
                )
                raise GenerationRateLimitExceeded(
                    retry_after=retry_after,
                    limit=max_starts,
                )

            state.started_at.append(now)
            state.active_count += 1

            return GenerationLease(self, telegram_id)

    async def _release(self, telegram_id: int):
        async with self._lock:
            state = self._users.get(telegram_id)

            if state is None:
                return

            if state.active_count > 0:
                state.active_count -= 1

            now = self._clock()
            self._prune_user(state, now)

            if state.active_count == 0 and not state.started_at:
                self._users.pop(telegram_id, None)


generation_guard = GenerationGuard()
