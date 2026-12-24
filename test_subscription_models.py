import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

import app.models
from app.database.database import Base
from app.models.subscription import (
    PaymentTransaction,
    SubscriptionPlan,
    SubscriptionPlanVariant,
    UsageRecord,
    UserSubscription,
)
from app.models.user import User


class SubscriptionModelTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tempdir = tempfile.TemporaryDirectory(
            prefix="nexus_subscription_"
        )
        db_path = Path(self.tempdir.name) / "subscription_test.db"
        self.engine = create_async_engine(
            f"sqlite+aiosqlite:///{db_path.as_posix()}"
        )

        @event.listens_for(self.engine.sync_engine, "connect")
        def enable_foreign_keys(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        self.Session = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    async def asyncTearDown(self):
        await self.engine.dispose()
        self.tempdir.cleanup()

    async def _create_user_and_plan(self, session):
        user = User(
            telegram_id=900000000099,
            full_name="Subscription Test",
            role="USER",
            is_active=True,
        )
        plan = SubscriptionPlan(
            code="TEST_MONTHLY",
            name="Test Monthly",
            description="Isolated test plan",
            is_active=True,
            monthly_quiz_limit=10,
            daily_quiz_limit=2,
            monthly_generation_limit=20,
            max_questions_per_quiz=50,
            max_source_characters=30000,
            price_minor_units=1000,
            currency="UZS",
        )
        session.add_all([user, plan])
        await session.flush()
        return user, plan

    async def test_model_creation_and_foreign_keys(self):
        now = datetime.now(timezone.utc)

        async with self.Session() as session:
            user, plan = await self._create_user_and_plan(session)

            subscription = UserSubscription(
                user_id=user.id,
                plan_id=plan.id,
                status="ACTIVE",
                starts_at=now,
                expires_at=now + timedelta(days=30),
                current_period_start=now,
                current_period_end=now + timedelta(days=30),
            )
            session.add(subscription)
            await session.flush()

            usage = UsageRecord(
                user_id=user.id,
                subscription_id=subscription.id,
                operation_type="QUIZ_GENERATION",
                status="RESERVED",
                period_start=now,
                period_end=now + timedelta(days=30),
                idempotency_key="test-generation-1",
                requested_questions=10,
            )
            payment = PaymentTransaction(
                user_id=user.id,
                subscription_id=subscription.id,
                plan_id=plan.id,
                provider="test",
                provider_reference="test-payment-1",
                amount_minor_units=1000,
                currency="UZS",
                status="PENDING",
            )
            session.add_all([usage, payment])
            await session.commit()

            self.assertIsNotNone(subscription.id)
            self.assertIsNotNone(usage.id)
            self.assertIsNotNone(payment.id)

        async with self.Session() as session:
            bad_usage = UsageRecord(
                user_id=999999,
                operation_type="QUIZ_GENERATION",
                status="RESERVED",
                period_start=now,
                period_end=now + timedelta(days=30),
                idempotency_key="invalid-user-usage",
                requested_questions=5,
            )
            session.add(bad_usage)
            with self.assertRaises(IntegrityError):
                await session.flush()


    async def test_subscription_plan_variants(self):
        async with self.Session() as session:
            _, plan = await self._create_user_and_plan(session)

            session.add(
                SubscriptionPlanVariant(
                    plan_id=plan.id,
                    duration_months=3,
                    price_minor_units=None,
                    currency="UZS",
                )
            )
            await session.commit()

            variants = (
                await session.scalars(
                    select(SubscriptionPlanVariant).where(
                        SubscriptionPlanVariant.plan_id == plan.id
                    )
                )
            ).all()

            self.assertEqual(len(variants), 1)
            self.assertEqual(variants[0].duration_months, 3)
            self.assertIsNone(variants[0].price_minor_units)

    async def test_variant_duration_must_be_supported(self):
        async with self.Session() as session:
            _, plan = await self._create_user_and_plan(session)

            session.add(
                SubscriptionPlanVariant(
                    plan_id=plan.id,
                    duration_months=2,
                    currency="UZS",
                )
            )

            with self.assertRaises(IntegrityError):
                await session.flush()

    async def test_variant_plan_duration_is_unique(self):
        async with self.Session() as session:
            _, plan = await self._create_user_and_plan(session)

            session.add_all([
                SubscriptionPlanVariant(
                    plan_id=plan.id,
                    duration_months=1,
                    currency="UZS",
                ),
                SubscriptionPlanVariant(
                    plan_id=plan.id,
                    duration_months=1,
                    currency="UZS",
                ),
            ])

            with self.assertRaises(IntegrityError):
                await session.flush()

    async def test_plan_code_is_unique(self):
        async with self.Session() as session:
            plan_one = SubscriptionPlan(
                code="UNIQUE_PLAN",
                name="First",
                monthly_quiz_limit=5,
                max_questions_per_quiz=20,
                max_source_characters=30000,
            )
            plan_two = SubscriptionPlan(
                code="UNIQUE_PLAN",
                name="Second",
                monthly_quiz_limit=5,
                max_questions_per_quiz=20,
                max_source_characters=30000,
            )
            session.add(plan_one)
            await session.flush()
            session.add(plan_two)
            with self.assertRaises(IntegrityError):
                await session.flush()

    async def test_usage_idempotency_key_is_unique(self):
        now = datetime.now(timezone.utc)

        async with self.Session() as session:
            user = User(
                telegram_id=900000000098,
                full_name="Usage Test",
                role="USER",
                is_active=True,
            )
            session.add(user)
            await session.flush()

            for key in ("duplicate-usage", "duplicate-usage"):
                session.add(UsageRecord(
                    user_id=user.id,
                    operation_type="QUIZ_GENERATION",
                    status="RESERVED",
                    period_start=now,
                    period_end=now + timedelta(days=30),
                    idempotency_key=key,
                    requested_questions=5,
                ))

            with self.assertRaises(IntegrityError):
                await session.flush()

    async def test_only_one_active_subscription_per_user(self):
        now = datetime.now(timezone.utc)

        async with self.Session() as session:
            user, plan = await self._create_user_and_plan(session)
            session.add_all([
                UserSubscription(
                    user_id=user.id,
                    plan_id=plan.id,
                    status="ACTIVE",
                    starts_at=now,
                    current_period_start=now,
                    current_period_end=now + timedelta(days=30),
                ),
                UserSubscription(
                    user_id=user.id,
                    plan_id=plan.id,
                    status="ACTIVE",
                    starts_at=now,
                    current_period_start=now,
                    current_period_end=now + timedelta(days=30),
                ),
            ])
            with self.assertRaises(IntegrityError):
                await session.flush()

    async def test_inactive_subscriptions_allow_history(self):
        now = datetime.now(timezone.utc)

        async with self.Session() as session:
            user, plan = await self._create_user_and_plan(session)
            session.add_all([
                UserSubscription(
                    user_id=user.id,
                    plan_id=plan.id,
                    status="EXPIRED",
                    starts_at=now - timedelta(days=60),
                    current_period_start=now - timedelta(days=60),
                    current_period_end=now - timedelta(days=30),
                ),
                UserSubscription(
                    user_id=user.id,
                    plan_id=plan.id,
                    status="CANCELLED",
                    starts_at=now - timedelta(days=30),
                    cancelled_at=now,
                    current_period_start=now - timedelta(days=30),
                    current_period_end=now,
                ),
            ])
            await session.commit()

            result = await session.execute(
                select(UserSubscription).where(
                    UserSubscription.user_id == user.id
                )
            )
            self.assertEqual(len(result.scalars().all()), 2)


if __name__ == "__main__":
    unittest.main()
