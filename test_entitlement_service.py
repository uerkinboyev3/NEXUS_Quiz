import unittest
from unittest.mock import AsyncMock, patch

from app.core.entitlement_config import FEATURE_CODES
from app.services.entitlement_service import (
    EntitlementConfigurationError,
    check_feature,
    get_effective_plan,
    get_user_entitlements,
)


class EntitlementServiceTests(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        patcher = patch(
            "app.services.entitlement_service.get_usage_summary",
            new_callable=AsyncMock,
        )
        self.mock_summary = patcher.start()
        self.addCleanup(patcher.stop)

    def set_plan(
        self,
        code,
        name,
        owner_bypass=False,
        monthly_limit=20,
    ):
        self.mock_summary.return_value = {
            "plan_code": code,
            "plan_name": name,
            "owner_bypass": owner_bypass,
            "monthly_generation_limit": monthly_limit,
            "max_questions_per_quiz": {
                "FREE": 10,
                "STANDARD": 20,
                "PRO": 50,
                "BUSINESS": 100,
                "SUPER": 100,
            }.get(code),
            "max_source_characters": 10000,
        }

    async def test_super_has_all_five_features(self):
        self.set_plan("SUPER", "Super", monthly_limit=None)

        result = await get_user_entitlements(12345)

        self.assertEqual(result["plan_code"], "SUPER")
        self.assertEqual(set(result["features"]), FEATURE_CODES)
        self.assertTrue(all(result["features"].values()))
        self.assertIsNone(result["monthly_generation_limit"])

    async def test_free_has_no_premium_features(self):
        self.set_plan("FREE", "Free")

        result = await get_user_entitlements(12345)

        self.assertTrue(
            all(value is False for value in result["features"].values())
        )

    async def test_standard_has_no_unapproved_premium_features(self):
        self.set_plan("STANDARD", "Standard", monthly_limit=250)

        result = await get_user_entitlements(12345)

        self.assertFalse(any(result["features"].values()))

    async def test_business_has_no_unapproved_premium_features(self):
        self.set_plan("BUSINESS", "Business", monthly_limit=3000)

        result = await get_user_entitlements(12345)

        self.assertFalse(any(result["features"].values()))

    async def test_owner_bypass_uses_super_entitlements(self):
        self.set_plan(
            "SUPER",
            "Super",
            owner_bypass=True,
            monthly_limit=None,
        )

        result = await get_user_entitlements(9165692481)

        self.assertTrue(result["owner_bypass"])
        self.assertTrue(all(result["features"].values()))

    async def test_effective_plan_returns_current_plan(self):
        self.set_plan("PRO", "Pro", monthly_limit=1000)

        result = await get_effective_plan(12345)

        self.assertEqual(result["plan_code"], "PRO")
        self.assertEqual(result["plan_name"], "Pro")
        self.assertEqual(result["monthly_generation_limit"], 1000)
        self.assertEqual(result["max_questions_per_quiz"], 50)
        self.assertEqual(result["max_source_characters"], 10000)

    async def test_unknown_plan_fails_closed(self):
        self.set_plan("UNKNOWN", "Unknown")

        with self.assertRaises(EntitlementConfigurationError):
            await get_user_entitlements(12345)

    async def test_unknown_feature_is_rejected(self):
        self.set_plan("SUPER", "Super", monthly_limit=None)

        with self.assertRaises(ValueError):
            await check_feature(12345, "UNKNOWN_FEATURE")

    async def test_feature_code_is_case_insensitive(self):
        self.set_plan("SUPER", "Super", monthly_limit=None)

        result = await check_feature(12345, "api_access")

        self.assertTrue(result)

    async def test_free_cannot_access_super_feature(self):
        self.set_plan("FREE", "Free")

        result = await check_feature(12345, "API_ACCESS")

        self.assertFalse(result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
