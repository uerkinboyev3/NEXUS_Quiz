import unittest
from unittest.mock import AsyncMock, patch

import bot


class PaidCustomCountTests(unittest.IsolatedAsyncioTestCase):
    def test_free_keyboard_hides_custom_button(self):
        keyboard = bot.create_count_keyboard(
            "draft1", max_questions=10, allow_custom=False
        )
        buttons = [
            button
            for row in keyboard.inline_keyboard
            for button in row
        ]
        self.assertEqual([b.text for b in buttons], ["5 ta", "10 ta"])
        self.assertFalse(any(b.callback_data.startswith("custom:") for b in buttons))

    def test_paid_keyboard_shows_custom_button(self):
        keyboard = bot.create_count_keyboard(
            "draft2", max_questions=50, allow_custom=True
        )
        buttons = [
            button
            for row in keyboard.inline_keyboard
            for button in row
        ]
        self.assertEqual(
            [b.text for b in buttons],
            ["5 ta", "10 ta", "20 ta", "30 ta", "50 ta", "O'zim kiritaman"],
        )

    async def test_free_policy_disallows_custom_count(self):
        with patch.object(bot, "SUBSCRIPTION_ENFORCEMENT_ENABLED", True), patch.object(
            bot,
            "get_effective_plan",
            new_callable=AsyncMock,
            return_value={
                "plan_code": "FREE",
                "max_questions_per_quiz": 10,
                "owner_bypass": False,
            },
        ):
            policy = await bot._get_question_count_policy(123)
        self.assertEqual(policy, {"max_questions": 10, "allow_custom": False})

    async def test_paid_policy_allows_custom_count(self):
        with patch.object(bot, "SUBSCRIPTION_ENFORCEMENT_ENABLED", True), patch.object(
            bot,
            "get_effective_plan",
            new_callable=AsyncMock,
            return_value={
                "plan_code": "PRO",
                "max_questions_per_quiz": 50,
                "owner_bypass": False,
            },
        ):
            policy = await bot._get_question_count_policy(123)
        self.assertEqual(policy, {"max_questions": 50, "allow_custom": True})

    async def test_owner_bypass_allows_custom_count(self):
        with patch.object(bot, "SUBSCRIPTION_ENFORCEMENT_ENABLED", True), patch.object(
            bot,
            "get_effective_plan",
            new_callable=AsyncMock,
            return_value={
                "plan_code": "SUPER",
                "max_questions_per_quiz": 100,
                "owner_bypass": True,
            },
        ):
            policy = await bot._get_question_count_policy(123)
        self.assertTrue(policy["allow_custom"])
        self.assertEqual(policy["max_questions"], 100)

    async def test_disabled_enforcement_preserves_legacy_behavior(self):
        with patch.object(bot, "SUBSCRIPTION_ENFORCEMENT_ENABLED", False), patch.object(
            bot, "get_effective_plan", new_callable=AsyncMock
        ) as get_plan:
            policy = await bot._get_question_count_policy(123)
        self.assertEqual(policy, {"max_questions": 500, "allow_custom": True})
        get_plan.assert_not_awaited()


if __name__ == "__main__":
    unittest.main(verbosity=2)
