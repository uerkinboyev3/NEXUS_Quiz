import asyncio
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

import app.database.init_db
from app.database.database import Base
from app.models.user import User
from app.models.subscription import SubscriptionPlan, UsageRecord
import app.services.subscription_service as service


async def main():
    owner_id = service.OWNER_TELEGRAM_ID
    role_only_id = owner_id + 101
    wrong_role_id = owner_id + 102

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False,
    )
    TestSessionLocal = async_sessionmaker(
        engine,
        expire_on_commit=False,
    )

    original_session_local = service.AsyncSessionLocal
    service.AsyncSessionLocal = TestSessionLocal

    passed = 0

    def check(condition, description):
        nonlocal passed
        assert condition, description
        passed += 1
        print(f"[PASS] {description}")

    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        now = datetime.now(timezone.utc)

        async with TestSessionLocal() as session:
            session.add_all([
                SubscriptionPlan(
                    code="FREE",
                    name="Free",
                    is_active=True,
                    monthly_quiz_limit=0,
                    daily_quiz_limit=None,
                    monthly_generation_limit=20,
                    max_questions_per_quiz=10,
                    max_source_characters=10000,
                    price_minor_units=0,
                    currency="UZS",
                ),
                SubscriptionPlan(
                    code="BUSINESS",
                    name="Business",
                    is_active=True,
                    monthly_quiz_limit=0,
                    daily_quiz_limit=None,
                    monthly_generation_limit=3000,
                    max_questions_per_quiz=10,
                    max_source_characters=10000,
                    price_minor_units=None,
                    currency="UZS",
                ),
                SubscriptionPlan(
                    code="SUPER",
                    name="SUPER",
                    is_active=True,
                    monthly_quiz_limit=0,
                    daily_quiz_limit=None,
                    monthly_generation_limit=None,
                    max_questions_per_quiz=10,
                    max_source_characters=10000,
                    price_minor_units=None,
                    currency="UZS",
                ),
            ])

            session.add_all([
                User(
                    telegram_id=owner_id,
                    full_name="Test Owner",
                    role="PRIMARY_OWNER",
                    is_active=True,
                    created_at=now,
                ),
                User(
                    telegram_id=role_only_id,
                    full_name="Role Only",
                    role="PRIMARY_OWNER",
                    is_active=True,
                    created_at=now,
                ),
                User(
                    telegram_id=wrong_role_id,
                    full_name="Wrong Role",
                    role="USER",
                    is_active=True,
                    created_at=now,
                ),
            ])
            await session.commit()

        print("\n--- OWNER SUPER TEST ---")

        # 1. Haqiqiy Owner uchun bypass.
        owner_result = await service.reserve_quiz_generation(
            telegram_id=owner_id,
            requested_questions=10,
            source_characters=1000,
            idempotency_key="isolated-owner-super-001",
        )

        check(
            owner_result.owner_bypass is True,
            "Haqiqiy Owner bypass huquqiga ega",
        )
        check(
            owner_result.plan_code == "SUPER",
            "Owner SUPER tarifini oladi",
        )
        check(
            owner_result.usage_record_id is None,
            "Owner uchun usage yozuvi yaratilmaydi",
        )

        # 2. Owner statistikasi.
        summary = await service.get_usage_summary(owner_id)

        check(
            summary["plan_code"] == "SUPER",
            "Owner statistikasi SUPER tarifini ko'rsatadi",
        )
        check(
            summary["owner_bypass"] is True,
            "Owner statistikasi bypass holatini ko'rsatadi",
        )
        check(
            summary["monthly_generation_limit"] is None
            and summary["monthly_remaining"] is None,
            "SUPER oylik savollar limiti cheksiz",
        )

        # 3. SUPER ommaviy tariflar ro'yxatida ko'rinadi.
        plans = await service.get_active_subscription_plans()
        public_codes = {plan["code"] for plan in plans}

        check(
            "SUPER" in public_codes,
            "SUPER ommaviy tariflar ro'yxatida mavjud",
        )

        # 4. Faqat PRIMARY_OWNER roli yetarli emas.
        role_only_result = await service.reserve_quiz_generation(
            telegram_id=role_only_id,
            requested_questions=5,
            source_characters=500,
            idempotency_key="isolated-role-only-001",
        )

        check(
            role_only_result.owner_bypass is False
            and role_only_result.plan_code == "FREE"
            and role_only_result.usage_record_id is not None,
            "Boshqa foydalanuvchining PRIMARY_OWNER roli bypass bermaydi",
        )

        # 5. Owner ID bor, lekin roli USER bo'lsa bypass berilmaydi.
        async with TestSessionLocal() as session:
            await session.execute(
                update(User)
                .where(User.telegram_id == owner_id)
                .values(role="USER")
            )
            await session.commit()

        wrong_role_result = await service.reserve_quiz_generation(
            telegram_id=owner_id,
            requested_questions=5,
            source_characters=500,
            idempotency_key="isolated-wrong-role-001",
        )

        check(
            wrong_role_result.owner_bypass is False
            and wrong_role_result.plan_code == "FREE"
            and wrong_role_result.usage_record_id is not None,
            "Owner ID bo'lsa ham USER roli bypass bermaydi",
        )

        print("\n-------------------------------")
        print(f"OWNER TEST NATIJASI: {passed}/8")
        print("OWNER SUPER TEST: SUCCESS")
        print("-------------------------------")

    finally:
        service.AsyncSessionLocal = original_session_local
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
