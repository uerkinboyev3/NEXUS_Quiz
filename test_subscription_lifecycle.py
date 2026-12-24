
import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

# Barcha modellarning Base.metadata ichida ro'yxatdan o'tishini ta'minlaymiz.
import app.database.init_db

from app.database.database import Base
from app.models.user import User
from app.models.subscription import SubscriptionPlan, UsageRecord

import app.services.subscription_service as subscription_service


TEST_TELEGRAM_ID = 777000111


async def main():
    # Asl ulanishni saqlab qolamiz.
    original_session_local = subscription_service.AsyncSessionLocal

    # Faqat xotirada ishlaydigan alohida test bazasi.
    test_engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False,
    )

    TestSessionLocal = async_sessionmaker(
        bind=test_engine,
        expire_on_commit=False,
    )

    subscription_service.AsyncSessionLocal = TestSessionLocal

    passed = 0

    def success(name):
        nonlocal passed
        passed += 1
        print(f"[PASS] {name}")

    async def expect_exception(call, expected_exception):
        try:
            await call
        except expected_exception:
            return True
        raise AssertionError(
            f"Kutilgan xatolik yuz bermadi: {expected_exception.__name__}"
        )

    try:
        # Test bazasidagi jadvallar.
        async with test_engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        # Test foydalanuvchisi va FREE tarifi.
        async with TestSessionLocal() as session:
            plan = SubscriptionPlan(
                code="FREE",
                name="Free Test",
                description="Test tarifi",
                is_active=True,
                monthly_quiz_limit=2,
                daily_quiz_limit=10,
                monthly_generation_limit=10,
                max_questions_per_quiz=10,
                max_source_characters=10000,
                price_minor_units=0,
                currency="UZS",
            )

            user = User(
                telegram_id=TEST_TELEGRAM_ID,
                full_name="Test User",
                role="USER",
                is_active=True,
            )

            session.add_all([plan, user])
            await session.commit()

        print("\n--- SUBSCRIPTION LIFECYCLE TEST ---")

        # 1. Reserve ishlashi.
        first = await subscription_service.reserve_quiz_generation(
            telegram_id=TEST_TELEGRAM_ID,
            requested_questions=5,
            source_characters=1000,
            idempotency_key="test-complete-001",
        )

        assert first.usage_record_id is not None
        assert first.plan_code == "FREE"
        success("Reserve yangi foydalanish yozuvini yaratdi")

        # 2. Idempotency: bir xil kalit ikkinchi yozuv yaratmasligi.
        duplicate = await subscription_service.reserve_quiz_generation(
            telegram_id=TEST_TELEGRAM_ID,
            requested_questions=5,
            source_characters=1000,
            idempotency_key="test-complete-001",
        )

        assert duplicate.usage_record_id == first.usage_record_id
        assert duplicate.already_exists is True
        success("Takroriy so'rov mavjud yozuvni qaytardi")

        # 3. Complete ishlashi.
        await subscription_service.complete_usage(
            first.usage_record_id
        )

        async with TestSessionLocal() as session:
            record = await session.get(
                UsageRecord,
                first.usage_record_id,
            )
            assert record.status == "COMPLETED"
            assert record.completed_at is not None

        success("Complete yozuvni COMPLETED holatiga o'tkazdi")

        # 4. Complete qayta chaqirilganda idempotent bo'lishi.
        await subscription_service.complete_usage(
            first.usage_record_id
        )
        success("Complete takroriy chaqiruvga xavfsiz javob berdi")

        # 5. Fail ishlashi.
        failed = await subscription_service.reserve_quiz_generation(
            telegram_id=TEST_TELEGRAM_ID,
            requested_questions=4,
            source_characters=500,
            idempotency_key="test-failed-001",
        )

        await subscription_service.fail_usage(
            failed.usage_record_id
        )

        async with TestSessionLocal() as session:
            record = await session.get(
                UsageRecord,
                failed.usage_record_id,
            )
            assert record.status == "FAILED"

        success("Fail yozuvni FAILED holatiga o'tkazdi")

        # 6. Release ishlashi.
        released = await subscription_service.reserve_quiz_generation(
            telegram_id=TEST_TELEGRAM_ID,
            requested_questions=3,
            source_characters=300,
            idempotency_key="test-released-001",
        )

        await subscription_service.release_usage(
            released.usage_record_id
        )

        async with TestSessionLocal() as session:
            record = await session.get(
                UsageRecord,
                released.usage_record_id,
            )
            assert record.status == "RELEASED"

        success("Release yozuvni RELEASED holatiga o'tkazdi")

        # 7. Limit tekshiruvi.
        # Birinchi COMPLETED yozuv hisoblanadi.
        # Ikkinchi rezervatsiya ham limitni band qiladi.
        second = await subscription_service.reserve_quiz_generation(
            telegram_id=TEST_TELEGRAM_ID,
            requested_questions=5,
            source_characters=1000,
            idempotency_key="test-limit-002",
        )

        assert second.usage_record_id is not None
        success("Oylik limit ichida yangi rezervatsiya yaratildi")

        # Endi hisoblangan foydalanish 2 taga yetdi.
        await expect_exception(
            subscription_service.reserve_quiz_generation(
                telegram_id=TEST_TELEGRAM_ID,
                requested_questions=5,
                source_characters=1000,
                idempotency_key="test-limit-003",
            ),
            subscription_service.SubscriptionLimitError,
        )

        success("Oylik limit tugaganda yangi so'rov rad etildi")

        # Qo'shimcha: foydalanish statistikasi.
        summary = await subscription_service.get_usage_summary(
            TEST_TELEGRAM_ID
        )

        assert summary["plan_code"] == "FREE"
        assert summary["monthly_used"] == 10

        success("Foydalanish statistikasi to'g'ri hisoblandi")

        print("\n--------------------------------")
        print(f"TEST NATIJASI: {passed}/9")
        print("SUBSCRIPTION LIFECYCLE: SUCCESS")
        print("--------------------------------")

    finally:
        # Asl bazaga ulanishni qaytaramiz.
        subscription_service.AsyncSessionLocal = original_session_local
        await test_engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())


