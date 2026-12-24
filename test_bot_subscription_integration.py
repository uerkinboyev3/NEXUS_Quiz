import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from app.services.generation_guard import GenerationGuard

import bot as nexus_bot


USER_ID = 777123456
SESSION_ID = 9876
USAGE_ID = 1234

QUESTIONS = [
    {
        "question": "Test savoli?",
        "options": ["Variant A", "Variant B", "Variant C", "Variant D"],
        "correct_index": 0,
        "needs_review": False,
        "explanation": "Test izohi",
        "subject": "Biologiya",
    }
]


class TestBotSubscriptionIntegration(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.stack = ExitStack()

        # Har bir test uchun mustaqil Guard.
        test_guard = GenerationGuard(
            plan_resolver=AsyncMock(
                return_value={"plan_code": "SUPER"}
            )
        )
        self.stack.enter_context(
            patch.object(nexus_bot, "generation_guard", test_guard)
        )

        self.message = SimpleNamespace(
            chat=SimpleNamespace(id=555111),
            message_id=444222,
            answer=AsyncMock(),
        )

        self.data = {
            "text": "Test uchun namunaviy matn.",
            "choice": "new",
            "question_count": 1,
            "filename": "integration_test.txt",
            "type": "Matn",
            "draft_id": "integration-test",
            "user_id": USER_ID,
            "chat_id": self.message.chat.id,
        }

        self.enforcement = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "SUBSCRIPTION_ENFORCEMENT_ENABLED",
                True,
            )
        )

        self.generate = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "generate_quiz",
                return_value=QUESTIONS,
            )
        )

        self.reserve = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "reserve_quiz_generation",
                new_callable=AsyncMock,
            )
        )
        self.reserve.return_value = SimpleNamespace(
            usage_record_id=USAGE_ID,
            plan_code="FREE",
            already_exists=False,
        )

        self.bind_usage = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "bind_usage_to_quiz_session",
                new_callable=AsyncMock,
            )
        )

        self.complete = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "complete_usage",
                new_callable=AsyncMock,
            )
        )

        self.recover = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "recover_reserved_usage_records",
                new_callable=AsyncMock,
                return_value=0,
            )
        )

        self.fail = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "fail_usage",
                new_callable=AsyncMock,
            )
        )

        self.finalize_consumption = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "finalize_usage_with_consumption",
                new_callable=AsyncMock,
            )
        )

        self.mark_failed = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "mark_quiz_session_failed",
                new_callable=AsyncMock,
                return_value=True,
            )
        )

        self.create_session = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "create_quiz_session",
                new_callable=AsyncMock,
                return_value=SESSION_ID,
            )
        )

        self.record_sent_count = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "record_telegram_sent_count",
                new_callable=AsyncMock,
                return_value=True,
            )
        )

        self.add_question = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "add_quiz_question",
                new_callable=AsyncMock,
            )
        )

        self.ready = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "mark_quiz_session_ready",
                new_callable=AsyncMock,
                return_value=True,
            )
        )

        self.completed_users = self.stack.enter_context(
            patch.object(
                nexus_bot,
                "get_completed_attempt_users",
                new_callable=AsyncMock,
                return_value=[],
            )
        )

        self.send_poll = self.stack.enter_context(
            patch.object(
                nexus_bot.bot,
                "send_poll",
                new_callable=AsyncMock,
                return_value=SimpleNamespace(
                    poll=SimpleNamespace(id="test-poll-001")
                ),
            )
        )

    async def asyncTearDown(self):
        self.stack.close()

    async def _run_generation_error(self, error_text):
        self.generate.side_effect = RuntimeError(error_text)
        self.message.answer.reset_mock()
        self.fail.reset_mock()

        await nexus_bot.generate_for_user(self.message, USER_ID, self.data)

        self.fail.assert_awaited_once_with(USAGE_ID)
        self.complete.assert_not_awaited()
        return self.message.answer.await_args_list[-1].args[0]

    async def test_daily_quota_indicators_show_daily_limit_message(self):
        for indicator in (
            "per day",
            "requests per day",
            "free_tier_requests",
            "daily limit",
        ):
            with self.subTest(indicator=indicator):
                message = await self._run_generation_error(
                    f"429 RESOURCE_EXHAUSTED: {indicator} exceeded"
                )
                self.assertIn("kunlik limiti", message)

    async def test_429_without_daily_details_shows_temporary_rate_limit(self):
        for error_text in (
            "HTTP 429 RESOURCE_EXHAUSTED: quota exceeded",
            "RESOURCE_EXHAUSTED: quota exceeded",
        ):
            with self.subTest(error_text=error_text):
                message = await self._run_generation_error(error_text)
                self.assertIn("vaqtincha", message)
                self.assertIn("ko'p so'rov", message)
                self.assertNotIn("kunlik limiti", message)

    async def test_server_errors_show_temporary_unavailable_message(self):
        for error_text in (
            "HTTP 503 UNAVAILABLE",
            "HTTP 504",
            "DEADLINE_EXCEEDED",
        ):
            with self.subTest(error_text=error_text):
                message = await self._run_generation_error(error_text)
                self.assertIn("serveri vaqtincha", message)

    async def test_other_errors_show_safe_generic_message(self):
        for error_text in (
            "QUOTA exceeded but no daily-limit detail or HTTP status",
            "Unrelated identifier 1429 in error details",
        ):
            with self.subTest(error_text=error_text):
                message = await self._run_generation_error(error_text)
                self.assertIn("texnik xatolik", message)
                self.assertNotIn("QUOTA", message)

    async def test_successful_generation_completes_usage(self):
        await nexus_bot.generate_for_user(self.message, USER_ID, self.data)

        self.reserve.assert_awaited_once()
        self.create_session.assert_awaited_once()
        self.send_poll.assert_awaited_once()
        self.ready.assert_awaited_once_with(SESSION_ID, expected_questions=1)

        self.bind_usage.assert_awaited_once_with(
            usage_record_id=USAGE_ID,
            quiz_session_id=SESSION_ID,
        )

        self.complete.assert_awaited_once_with(
            usage_record_id=USAGE_ID,
            quiz_session_id=SESSION_ID,
        )

        self.fail.assert_not_awaited()
        print("[PASS] Successful generation -> COMPLETED")

    async def test_duplicate_request_stops_generation(self):
        self.reserve.return_value = SimpleNamespace(
            usage_record_id=USAGE_ID,
            plan_code="FREE",
            already_exists=True,
        )

        await nexus_bot.generate_for_user(self.message, USER_ID, self.data)

        self.reserve.assert_awaited_once()
        self.generate.assert_not_called()
        self.create_session.assert_not_awaited()
        self.send_poll.assert_not_awaited()
        self.complete.assert_not_awaited()
        self.fail.assert_not_awaited()

        print("[PASS] Duplicate request -> generation stopped")

    async def test_generation_error_fails_usage(self):
        self.generate.side_effect = RuntimeError(
            "Synthetic AI failure for isolated test"
        )

        await nexus_bot.generate_for_user(self.message, USER_ID, self.data)

        self.fail.assert_awaited_once_with(USAGE_ID)
        self.complete.assert_not_awaited()
        self.ready.assert_not_awaited()

        print("[PASS] Generation error -> FAILED")

    async def test_ready_transition_failure_counts_sent_questions(self):
        self.ready.return_value = False

        await nexus_bot.generate_for_user(self.message, USER_ID, self.data)

        self.mark_failed.assert_awaited_once_with(
            SESSION_ID,
            telegram_sent_count=1,
        )
        self.finalize_consumption.assert_awaited_once_with(
            usage_record_id=USAGE_ID,
            quiz_session_id=SESSION_ID,
            consumed_questions=1,
        )
        self.fail.assert_not_awaited()
        self.complete.assert_not_awaited()

        print("[PASS] READY failure -> FAILED")

    async def test_partial_delivery_counts_only_sent_questions(self):
        self.data["question_count"] = 2
        self.generate.return_value = QUESTIONS * 2
        self.send_poll.side_effect = [
            SimpleNamespace(poll=SimpleNamespace(id="poll-1")),
            RuntimeError("Synthetic Telegram send failure"),
        ]

        await nexus_bot.generate_for_user(self.message, USER_ID, self.data)

        self.assertEqual(self.send_poll.await_count, 2)
        self.add_question.assert_awaited_once()
        self.mark_failed.assert_awaited_once_with(
            SESSION_ID,
            telegram_sent_count=1,
        )
        self.finalize_consumption.assert_awaited_once_with(
            usage_record_id=USAGE_ID,
            quiz_session_id=SESSION_ID,
            consumed_questions=1,
        )
        self.fail.assert_not_awaited()
        self.complete.assert_not_awaited()

        print("[PASS] Partial delivery -> only sent questions counted")

    async def test_database_error_after_poll_sent_counts_partial_delivery(self):
        self.add_question.side_effect = RuntimeError(
            "Synthetic database insert failure"
        )

        await nexus_bot.generate_for_user(self.message, USER_ID, self.data)

        self.send_poll.assert_awaited_once()
        self.record_sent_count.assert_awaited_once_with(SESSION_ID)

        self.mark_failed.assert_awaited_once_with(
            SESSION_ID,
            telegram_sent_count=1,
        )
        self.finalize_consumption.assert_awaited_once_with(
            usage_record_id=USAGE_ID,
            quiz_session_id=SESSION_ID,
            consumed_questions=1,
        )

        self.fail.assert_not_awaited()
        self.complete.assert_not_awaited()
        self.ready.assert_not_awaited()

        print("[PASS] Database error after poll -> partial delivery counted")

    async def test_complete_error_does_not_fail_ready_usage(self):
        self.complete.side_effect = RuntimeError(
            "Synthetic completion database failure"
        )

        await nexus_bot.generate_for_user(self.message, USER_ID, self.data)

        self.ready.assert_awaited_once_with(SESSION_ID, expected_questions=1)
        self.assertEqual(self.complete.await_count, 3)
        self.recover.assert_awaited_once()
        self.fail.assert_not_awaited()
        self.finalize_consumption.assert_not_awaited()

        messages = [
            str(call.args[0])
            for call in self.message.answer.await_args_list
            if call.args
        ]

        self.assertTrue(
            any("Test savollari muvaffaqiyatli yuborildi!" in msg for msg in messages),
            "READY test uchun muvaffaqiyat xabari yuborilmadi.",
        )

        print("[PASS] Post-READY error -> usage not marked FAILED")


if __name__ == "__main__":
    unittest.main(verbosity=2)

