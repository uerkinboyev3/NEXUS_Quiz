import unittest

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

import app.database.init_db
from app.database.database import Base
from app.models.subscription import SubscriptionPlan, SubscriptionPlanVariant
import app.database.subscription_seed as seed_module


class SubscriptionSeedSafetyTest(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.engine = create_async_engine(
            "sqlite+aiosqlite:///:memory:"
        )
        self.sessions = async_sessionmaker(
            self.engine,
            expire_on_commit=False,
        )
        self.original_sessions = seed_module.AsyncSessionLocal
        seed_module.AsyncSessionLocal = self.sessions

        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    async def asyncTearDown(self):
        seed_module.AsyncSessionLocal = self.original_sessions
        await self.engine.dispose()

    async def test_variants_are_seeded_and_existing_prices_preserved(self):
        await seed_module.seed_subscription_plans()

        async with self.sessions() as session:
            plans = (
                await session.scalars(
                    select(SubscriptionPlan).where(
                        SubscriptionPlan.code.in_(
                            ("STANDARD", "PRO", "SUPER")
                        )
                    )
                )
            ).all()

            self.assertEqual(len(plans), 3)

            variants = (
                await session.scalars(
                    select(SubscriptionPlanVariant)
                )
            ).all()

            self.assertEqual(len(variants), 12)

            standard = next(
                plan for plan in plans if plan.code == "STANDARD"
            )

            one_month = next(
                variant for variant in variants
                if variant.plan_id == standard.id
                and variant.duration_months == 1
            )

            one_month.price_minor_units = 250000
            await session.commit()

        await seed_module.seed_subscription_plans()

        async with self.sessions() as session:
            variants = (
                await session.scalars(
                    select(SubscriptionPlanVariant)
                )
            ).all()

            self.assertEqual(len(variants), 12)

            standard = await session.scalar(
                select(SubscriptionPlan).where(
                    SubscriptionPlan.code == "STANDARD"
                )
            )

            one_month = await session.scalar(
                select(SubscriptionPlanVariant).where(
                    SubscriptionPlanVariant.plan_id == standard.id,
                    SubscriptionPlanVariant.duration_months == 1,
                )
            )

            self.assertEqual(one_month.price_minor_units, 250000)

            super_plan = await session.scalar(
                select(SubscriptionPlan).where(
                    SubscriptionPlan.code == "SUPER"
                )
            )
            self.assertIsNotNone(super_plan)

        print("[PASS] 12 subscription variants seeded")
        print("[PASS] Existing variant price preserved")
        print("[PASS] SUPER plan created")

    async def test_existing_plan_is_preserved(self):
        await seed_module.seed_subscription_plans()

        async with self.sessions() as session:
            plan = await session.scalar(
                select(SubscriptionPlan).where(
                    SubscriptionPlan.code == "FREE"
                )
            )

            self.assertIsNotNone(plan)

            plan.name = "Custom FREE"
            plan.monthly_quiz_limit = 77
            plan.max_questions_per_quiz = 9
            plan.max_source_characters = 1234
            plan.price_minor_units = 12345

            await session.commit()

        await seed_module.seed_subscription_plans()

        async with self.sessions() as session:
            plan = await session.scalar(
                select(SubscriptionPlan).where(
                    SubscriptionPlan.code == "FREE"
                )
            )

            self.assertEqual(plan.name, "Custom FREE")
            self.assertEqual(plan.monthly_quiz_limit, 77)
            self.assertEqual(plan.max_questions_per_quiz, 9)
            self.assertEqual(plan.max_source_characters, 1234)
            self.assertEqual(plan.price_minor_units, 12345)

            count = await session.scalar(
                select(func.count(SubscriptionPlan.id))
            )

            self.assertEqual(count, 5)

        print("[PASS] Existing plan settings preserved")
        print("[PASS] No duplicate subscription plans")

if __name__ == "__main__":
    unittest.main(verbosity=2)
