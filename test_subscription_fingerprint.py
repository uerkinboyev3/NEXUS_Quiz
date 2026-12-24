import asyncio

from sqlalchemy import update
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

import app.database.init_db
from app.database.database import Base
from app.models.user import User
from app.models.subscription import SubscriptionPlan, UsageRecord
import app.services.subscription_service as service


async def main():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    TestSession = async_sessionmaker(engine, expire_on_commit=False)
    original = service.AsyncSessionLocal
    service.AsyncSessionLocal = TestSession
    passed = 0

    def ok(message):
        nonlocal passed
        passed += 1
        print(f"[PASS] {message}")

    async def must_reject(**kwargs):
        try:
            await service.reserve_quiz_generation(**kwargs)
        except service.SubscriptionError:
            return
        raise AssertionError("SubscriptionError kutilgan edi.")

    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with TestSession() as session:
            session.add(SubscriptionPlan(
                code="FREE",
                name="Free",
                description="Test",
                is_active=True,
                monthly_quiz_limit=0,
                daily_quiz_limit=None,
                monthly_generation_limit=1000,
                max_questions_per_quiz=50,
                max_source_characters=100000,
                price_minor_units=0,
                currency="UZS",
            ))
            session.add_all([
                User(
                    telegram_id=777000111,
                    full_name="User One",
                    role="USER",
                    is_active=True,
                ),
                User(
                    telegram_id=777000112,
                    full_name="User Two",
                    role="USER",
                    is_active=True,
                ),
            ])
            await session.commit()

        base = dict(
            telegram_id=777000111,
            requested_questions=5,
            source_characters=1000,
        )

        # 1. Bir xil parametrlar va kalit.
        first = await service.reserve_quiz_generation(
            **base, idempotency_key="fp-identical"
        )
        duplicate = await service.reserve_quiz_generation(
            **base, idempotency_key="fp-identical"
        )
        assert duplicate.already_exists
        assert duplicate.usage_record_id == first.usage_record_id
        ok("Bir xil parametrlar idempotent ishlaydi")

        # 2. Savollar soni o'zgargan.
        await must_reject(
            **{**base, "requested_questions": 6},
            idempotency_key="fp-identical",
        )
        ok("Savollar soni o'zgarsa so'rov rad etiladi")

        # 3. Manba matni hajmi o'zgargan.
        await must_reject(
            **{**base, "source_characters": 1001},
            idempotency_key="fp-identical",
        )
        ok("Manba hajmi o'zgarsa so'rov rad etiladi")

        # 4. Boshqa foydalanuvchi shu kalitni ishlatadi.
        await must_reject(
            telegram_id=777000112,
            requested_questions=5,
            source_characters=1000,
            idempotency_key="fp-identical",
        )
        ok("Boshqa foydalanuvchi kalitni ishlata olmaydi")

        # 5. Eski yozuvda fingerprint yo'q.
        legacy = await service.reserve_quiz_generation(
            **base, idempotency_key="fp-legacy"
        )

        async with TestSession() as session:
            await session.execute(
                update(UsageRecord)
                .where(UsageRecord.id == legacy.usage_record_id)
                .values(request_fingerprint=None)
            )
            await session.commit()

        await must_reject(
            **base, idempotency_key="fp-legacy"
        )
        ok("Fingerprint yo'q eski yozuv xavfsiz rad etiladi")

        print(f"\nFINGERPRINT TEST: {passed}/5 SUCCESS")

    finally:
        service.AsyncSessionLocal = original
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
