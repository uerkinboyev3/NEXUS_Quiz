import unittest
from unittest.mock import AsyncMock, patch

import bot


class BotLifecycleTest(unittest.IsolatedAsyncioTestCase):

    async def run_main(self, failure=None, close_failure=False):
        with (
            patch.object(bot, "init_db", new_callable=AsyncMock) as init,
            patch.object(bot, "seed_database", new_callable=AsyncMock) as seed,
            patch.object(bot, "seed_subscription_plans", new_callable=AsyncMock) as plans,
            patch.object(bot, "recover_reserved_usage_records", new_callable=AsyncMock, return_value=0) as recover_reserved,
            patch.object(bot, "recover_stale_open_usage_records", new_callable=AsyncMock, return_value=0) as recover_stale,
            patch.object(bot.dp, "start_polling", new_callable=AsyncMock) as polling,
            patch.object(bot.bot, "set_my_commands", new_callable=AsyncMock) as commands,
            patch.object(bot.bot.session, "close", new_callable=AsyncMock) as close,
            patch.object(type(bot.database_module.engine), "dispose", new_callable=AsyncMock) as dispose,
        ):
            if failure:
                target = {
                    "init": init,
                    "seed": seed,
                    "plans": plans,
                    "polling": polling,
                }[failure]
                target.side_effect = RuntimeError("simulated failure")

            if close_failure:
                close.side_effect = RuntimeError("close failure")

            if failure or close_failure:
                with self.assertRaises(RuntimeError):
                    await bot.main()
            else:
                await bot.main()

            self.assertGreaterEqual(close.await_count, 1)
            dispose.assert_awaited_once()

            if failure == "init":
                seed.assert_not_awaited()
                plans.assert_not_awaited()
                polling.assert_not_awaited()
                recover_reserved.assert_not_awaited()
                recover_stale.assert_not_awaited()

            elif failure == "seed":
                init.assert_awaited_once()
                plans.assert_not_awaited()
                polling.assert_not_awaited()
                recover_reserved.assert_not_awaited()
                recover_stale.assert_not_awaited()

            elif failure == "plans":
                init.assert_awaited_once()
                seed.assert_awaited_once()
                polling.assert_not_awaited()
                recover_reserved.assert_not_awaited()
                recover_stale.assert_not_awaited()

            elif failure == "polling":
                init.assert_awaited_once()
                seed.assert_awaited_once()
                plans.assert_awaited_once()
                recover_reserved.assert_awaited_once()
                recover_stale.assert_awaited_once_with(stale_after_minutes=10)

            elif failure is None:
                init.assert_awaited_once()
                seed.assert_awaited_once()
                plans.assert_awaited_once()
                polling.assert_awaited_once_with(
                    bot.bot,
                    close_bot_session=False,
                )
                commands.assert_awaited_once()
                recover_reserved.assert_awaited_once()
                recover_stale.assert_awaited_once_with(stale_after_minutes=10)

    async def test_successful_lifecycle(self):
        await self.run_main()
        print("[PASS] Successful lifecycle")

    async def test_init_failure(self):
        await self.run_main("init")
        print("[PASS] Init failure cleanup")

    async def test_core_seed_failure(self):
        await self.run_main("seed")
        print("[PASS] Core seed failure cleanup")

    async def test_subscription_seed_failure(self):
        await self.run_main("plans")
        print("[PASS] Subscription seed failure cleanup")

    async def test_polling_failure(self):
        await self.run_main("polling")
        print("[PASS] Polling failure cleanup")

    async def test_database_cleanup_if_session_close_fails(self):
        await self.run_main(close_failure=True)
        print("[PASS] Database cleanup after session close failure")


if __name__ == "__main__":
    unittest.main(verbosity=2)
