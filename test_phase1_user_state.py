import asyncio
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import bot
from app.services.generation_guard import GenerationGuard
from app.states.quiz import QuizStates


class DraftTTLTests(unittest.TestCase):
    def test_fresh_draft_is_valid(self):
        self.assertFalse(
            bot.is_draft_expired({"created_at": time.time()})
        )

    def test_old_draft_is_expired(self):
        self.assertTrue(
            bot.is_draft_expired({"created_at": time.time() - 901})
        )

    def test_missing_timestamp_is_expired(self):
        self.assertTrue(bot.is_draft_expired({}))

    def test_boolean_timestamp_is_rejected(self):
        self.assertTrue(bot.is_draft_expired({"created_at": True}))

    def test_future_timestamp_is_rejected(self):
        self.assertTrue(
            bot.is_draft_expired({"created_at": time.time() + 60})
        )


class FSMIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def test_users_have_independent_states(self):
        storage = bot.MemoryStorage()
        from aiogram.fsm.context import FSMContext
        from aiogram.fsm.storage.base import StorageKey

        state_a = FSMContext(
            storage=storage,
            key=StorageKey(bot_id=1, chat_id=100, user_id=10),
        )
        state_b = FSMContext(
            storage=storage,
            key=StorageKey(bot_id=1, chat_id=200, user_id=20),
        )

        await state_a.set_state(QuizStates.waiting_for_mode)
        await state_a.update_data(draft_id="draft-A")

        await state_b.set_state(QuizStates.waiting_for_count)
        await state_b.update_data(draft_id="draft-B")

        self.assertEqual(
            await state_a.get_state(),
            QuizStates.waiting_for_mode.state,
        )
        self.assertEqual(
            await state_b.get_state(),
            QuizStates.waiting_for_count.state,
        )
        self.assertEqual((await state_a.get_data())["draft_id"], "draft-A")
        self.assertEqual((await state_b.get_data())["draft_id"], "draft-B")

        await state_a.clear()

        self.assertIsNone(await state_a.get_state())
        self.assertEqual(
            (await state_b.get_data())["draft_id"],
            "draft-B",
        )


class CallbackValidationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.storage = bot.MemoryStorage()
        from aiogram.fsm.context import FSMContext
        from aiogram.fsm.storage.base import StorageKey

        self.state = FSMContext(
            storage=self.storage,
            key=StorageKey(bot_id=1, chat_id=100, user_id=10),
        )
        await self.state.set_state(QuizStates.waiting_for_mode)
        await self.state.update_data(
            draft_id="draft-A",
            created_at=time.time(),
            user_id=10,
            chat_id=100,
        )

        self.callback = SimpleNamespace(
            message=SimpleNamespace(
                chat=SimpleNamespace(id=100)
            ),
            from_user=SimpleNamespace(id=10),
            answer=AsyncMock(),
        )

    async def test_valid_callback_returns_data(self):
        result = await bot.validate_draft_callback(
            self.callback,
            self.state,
            "draft-A",
            QuizStates.waiting_for_mode,
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["draft_id"], "draft-A")

    async def test_stale_draft_is_rejected(self):
        result = await bot.validate_draft_callback(
            self.callback,
            self.state,
            "old-draft",
            QuizStates.waiting_for_mode,
        )
        self.assertIsNone(result)

    async def test_other_user_callback_is_rejected(self):
        self.callback.from_user.id = 99

        result = await bot.validate_draft_callback(
            self.callback,
            self.state,
            "draft-A",
            QuizStates.waiting_for_mode,
        )
        self.assertIsNone(result)

    async def test_wrong_chat_callback_is_rejected(self):
        self.callback.message.chat.id = 999

        result = await bot.validate_draft_callback(
            self.callback,
            self.state,
            "draft-A",
            QuizStates.waiting_for_mode,
        )
        self.assertIsNone(result)

    async def test_expired_callback_clears_state(self):
        await self.state.update_data(
            created_at=time.time() - 901
        )

        result = await bot.validate_draft_callback(
            self.callback,
            self.state,
            "draft-A",
            QuizStates.waiting_for_mode,
        )

        self.assertIsNone(result)
        self.assertIsNone(await self.state.get_state())
        self.callback.answer.assert_awaited_once()


class GenerationLockTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_guard = bot.generation_guard
        bot.generation_guard = GenerationGuard(
            plan_resolver=AsyncMock(return_value={"plan_code": "FREE"})
        )

    async def asyncTearDown(self):
        bot.generation_guard = self.original_guard

    async def test_duplicate_generation_is_blocked(self):
        message = SimpleNamespace(
            chat=SimpleNamespace(id=100),
            answer=AsyncMock(),
        )
        entered = asyncio.Event()
        release = asyncio.Event()

        async def fake_generation(message, user_id, data):
            entered.set()
            await release.wait()

        with patch.object(
            bot,
            "_generate_for_user",
            new=AsyncMock(side_effect=fake_generation),
        ) as mocked:
            first = asyncio.create_task(
                bot.generate_for_user(message, 10, {"draft_id": "A"})
            )

            await entered.wait()

            await bot.generate_for_user(
                message, 10, {"draft_id": "B"}
            )

            message.answer.assert_awaited_once()
            mocked.assert_awaited_once()

            release.set()
            await first

    async def test_different_users_can_generate_in_parallel(self):
        message = SimpleNamespace(
            chat=SimpleNamespace(id=100),
            answer=AsyncMock(),
        )
        entered = set()
        both_entered = asyncio.Event()
        release = asyncio.Event()

        async def fake_generation(message, user_id, data):
            entered.add(user_id)
            if len(entered) == 2:
                both_entered.set()
            await release.wait()

        with patch.object(
            bot,
            "_generate_for_user",
            new=AsyncMock(side_effect=fake_generation),
        ):
            first = asyncio.create_task(
                bot.generate_for_user(message, 10, {"draft_id": "A"})
            )
            second = asyncio.create_task(
                bot.generate_for_user(message, 20, {"draft_id": "B"})
            )

            await asyncio.wait_for(both_entered.wait(), timeout=2)

            self.assertEqual(entered, {10, 20})

            release.set()
            await asyncio.gather(first, second)


if __name__ == "__main__":
    unittest.main(verbosity=2)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey


class CustomCountTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.storage = bot.MemoryStorage()
        self.state = FSMContext(
            storage=self.storage,
            key=StorageKey(bot_id=1, chat_id=100, user_id=10),
        )
        await self.state.set_state(QuizStates.waiting_for_custom_count)
        await self.state.update_data(
            draft_id="draft-A",
            created_at=time.time(),
            user_id=10,
            chat_id=100,
        )

        self.message = SimpleNamespace(
            from_user=SimpleNamespace(id=10),
            chat=SimpleNamespace(id=100),
            text="25",
            answer=AsyncMock(),
        )

    async def test_non_numeric_count_does_not_generate(self):
        self.message.text = "abc"

        with patch.object(bot, "generate_for_user", new=AsyncMock()) as mocked:
            await bot.text_handler(self.message, self.state)
            mocked.assert_not_awaited()

        self.assertEqual(
            await self.state.get_state(),
            QuizStates.waiting_for_custom_count.state,
        )

    async def test_out_of_range_counts_do_not_generate(self):
        for value in ("0", "501"):
            with self.subTest(value=value):
                self.message.text = value

                with (
                    patch.object(
                        bot, "_get_question_count_policy",
                        new=AsyncMock(return_value={
                            "max_questions": 10,
                            "allow_custom": True,
                        }),
                    ),
                    patch.object(
                        bot, "generate_for_user", new=AsyncMock()
                    ) as mocked,
                ):
                    await bot.text_handler(self.message, self.state)
                    mocked.assert_not_awaited()

                self.assertEqual(
                    await self.state.get_state(),
                    QuizStates.waiting_for_custom_count.state,
                )

    async def test_expired_custom_count_clears_session(self):
        await self.state.update_data(
            created_at=time.time() - 901
        )

        with patch.object(bot, "generate_for_user", new=AsyncMock()) as mocked:
            await bot.text_handler(self.message, self.state)
            mocked.assert_not_awaited()

        self.assertIsNone(await self.state.get_state())

    async def test_valid_custom_count_starts_generation(self):
        with (
            patch.object(
                bot, "_get_question_count_policy",
                new=AsyncMock(return_value={
                    "max_questions": 50,
                    "allow_custom": True,
                }),
            ),
            patch.object(bot, "generate_for_user", new=AsyncMock()) as mocked,
        ):
            await bot.text_handler(self.message, self.state)

            mocked.assert_awaited_once()
            args = mocked.await_args.args
            self.assertEqual(args[1], 10)
            self.assertEqual(args[2]["question_count"], 25)

        self.assertIsNone(await self.state.get_state())
