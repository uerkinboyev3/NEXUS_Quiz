import unittest

from app.services.generation_guard import (
    GenerationGuard,
    GenerationConcurrencyExceeded,
    GenerationRateLimitExceeded,
    GenerationGuardConfigurationError,
)


class FakeClock:
    def __init__(self):
        self.value = 1000.0

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class GenerationGuardTests(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.clock = FakeClock()
        self.plans = {}

        async def resolve_plan(telegram_id):
            return {
                "plan_code": self.plans.get(telegram_id, "FREE")
            }

        self.guard = GenerationGuard(
            plan_resolver=resolve_plan,
            clock=self.clock,
        )

    async def test_free_allows_one_parallel_task(self):
        first = await self.guard.acquire(101)

        with self.assertRaises(GenerationConcurrencyExceeded) as context:
            await self.guard.acquire(101)

        self.assertEqual(context.exception.limit, 1)
        await first.release()

        second = await self.guard.acquire(101)
        await second.release()

    async def test_pro_allows_two_parallel_tasks(self):
        self.plans[102] = "PRO"

        first = await self.guard.acquire(102)
        second = await self.guard.acquire(102)

        with self.assertRaises(GenerationConcurrencyExceeded):
            await self.guard.acquire(102)

        await first.release()
        await second.release()

    async def test_business_allows_three_parallel_tasks(self):
        self.plans[103] = "BUSINESS"

        leases = [
            await self.guard.acquire(103)
            for _ in range(3)
        ]

        with self.assertRaises(GenerationConcurrencyExceeded):
            await self.guard.acquire(103)

        for lease in leases:
            await lease.release()

    async def test_super_allows_five_parallel_tasks(self):
        self.plans[104] = "SUPER"

        leases = [
            await self.guard.acquire(104)
            for _ in range(5)
        ]

        with self.assertRaises(GenerationConcurrencyExceeded) as context:
            await self.guard.acquire(104)

        self.assertEqual(context.exception.limit, 5)

        for lease in leases:
            await lease.release()

    async def test_free_rate_limit_rejects_third_start(self):
        first = await self.guard.acquire(105)
        await first.release()

        second = await self.guard.acquire(105)
        await second.release()

        with self.assertRaises(GenerationRateLimitExceeded) as context:
            await self.guard.acquire(105)

        self.assertEqual(context.exception.limit, 2)
        self.assertEqual(context.exception.retry_after, 60)

    async def test_rate_limit_resets_after_window(self):
        first = await self.guard.acquire(106)
        await first.release()

        second = await self.guard.acquire(106)
        await second.release()

        self.clock.advance(60)

        third = await self.guard.acquire(106)
        await third.release()

    async def test_different_users_have_independent_limits(self):
        first = await self.guard.acquire(107)
        second = await self.guard.acquire(108)

        await first.release()
        await second.release()

    async def test_concurrency_rejection_does_not_consume_rate_slot(self):
        first = await self.guard.acquire(109)

        with self.assertRaises(GenerationConcurrencyExceeded):
            await self.guard.acquire(109)

        await first.release()

        second = await self.guard.acquire(109)
        await second.release()

        # Ikki muvaffaqiyatli startdan keyin uchinchisi rate limitga tushadi.
        with self.assertRaises(GenerationRateLimitExceeded):
            await self.guard.acquire(109)

    async def test_release_is_idempotent(self):
        lease = await self.guard.acquire(110)

        await lease.release()
        await lease.release()

        next_lease = await self.guard.acquire(110)
        await next_lease.release()

    async def test_unknown_plan_fails_closed(self):
        self.plans[111] = "UNKNOWN"

        with self.assertRaises(GenerationGuardConfigurationError):
            await self.guard.acquire(111)


if __name__ == "__main__":
    unittest.main(verbosity=2)
