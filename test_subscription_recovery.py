import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

import app.database.init_db

from app.database.database import Base
from app.models.user import User
from app.models.subscription import UsageRecord
from app.models.quiz_tracking import QuizSession

import app.services.subscription_service as service


async def main():
    original_session_local = service.AsyncSessionLocal

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False,
    )

    TestSessionLocal = async_sessionmaker(
        bind=engine,
        expire_on_commit=False,
    )

    service.AsyncSessionLocal = TestSessionLocal

    passed = 0

    def success(name):
        nonlocal passed
        passed += 1
        print(f"[PASS] {name}")

    async def expect_error(call):
        try:
            await call
        except service.SubscriptionError:
            return
        raise AssertionError("SubscriptionError kutilgan edi.")

    now = datetime.now(timezone.utc).replace(tzinfo=None)

    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with TestSessionLocal() as session:
            user = User(
                telegram_id=777000222,
                full_name="Recovery Test User",
                role="USER",
                is_active=True,
            )
            session.add(user)
            await session.flush()

            binding_session = QuizSession(
                creator_telegram_id=777000222,
                chat_id=777000222,
                subject="Binding test",
                status="OPEN",
                total_questions=1,
            )

            ready_session = QuizSession(
                creator_telegram_id=777000222,
                chat_id=777000222,
                subject="Ready test",
                status="READY",
                total_questions=2,
            )

            open_session = QuizSession(
                creator_telegram_id=777000222,
                chat_id=777000222,
                subject="Open test",
                status="OPEN",
                total_questions=2,
            )

            session.add_all([
                binding_session,
                ready_session,
                open_session,
            ])
            await session.flush()

            def make_usage(key, status="RESERVED", session_id=None):
                return UsageRecord(
                    user_id=user.id,
                    subscription_id=None,
                    operation_type="QUIZ_GENERATION",
                    status=status,
                    period_start=now,
                    period_end=now + timedelta(days=30),
                    quiz_session_id=session_id,
                    idempotency_key=key,
                    requested_questions=2,
                )

            binding_usage = make_usage("recovery-binding")
            ready_usage = make_usage(
                "recovery-ready",
                session_id=ready_session.id,
            )
            open_usage = make_usage(
                "recovery-open",
                session_id=open_session.id,
            )
            unbound_usage = make_usage("recovery-unbound")
            failed_usage = make_usage(
                "recovery-failed",
                status="FAILED",
                session_id=ready_session.id,
            )
            completed_usage = make_usage(
                "recovery-completed",
                status="COMPLETED",
                session_id=ready_session.id,
            )

            session.add_all([
                binding_usage,
                ready_usage,
                open_usage,
                unbound_usage,
                failed_usage,
                completed_usage,
            ])

            await session.commit()

            binding_id = binding_usage.id
            binding_session_id = binding_session.id
            ready_usage_id = ready_usage.id
            open_usage_id = open_usage.id
            unbound_usage_id = unbound_usage.id
            failed_usage_id = failed_usage.id
            completed_usage_id = completed_usage.id

        print("\n--- SUBSCRIPTION RECOVERY TEST ---")

        # 1. RESERVED yozuvni sessiyaga bog'lash.
        result = await service.bind_usage_to_quiz_session(
            binding_id,
            binding_session_id,
        )
        assert result is True

        async with TestSessionLocal() as session:
            record = await session.get(UsageRecord, binding_id)
            assert record.quiz_session_id == binding_session_id

        success("RESERVED yozuv sessiyaga bog'landi")

        # 2. Bir xil sessiyaga qayta bog'lash.
        result = await service.bind_usage_to_quiz_session(
            binding_id,
            binding_session_id,
        )
        assert result is False
        success("Takroriy bog'lash xavfsiz ishladi")

        # 3. Boshqa sessiyaga bog'lash taqiqlanadi.
        await expect_error(
            service.bind_usage_to_quiz_session(
                binding_id,
                999999,
            )
        )
        success("Boshqa sessiyaga bog'lash rad etildi")

        # 4. Mavjud bo'lmagan yozuv rad etiladi.
        await expect_error(
            service.bind_usage_to_quiz_session(
                999999,
                binding_session_id,
            )
        )
        success("Mavjud bo'lmagan yozuv rad etildi")

        # 5. RESERVED bo'lmagan yozuv bog'lanmaydi.
        await expect_error(
            service.bind_usage_to_quiz_session(
                failed_usage_id,
                binding_session_id,
            )
        )
        success("FAILED yozuvni bog'lash rad etildi")

        # 6. READY sessiyadagi RESERVED yozuv tiklanadi.
        recovered = await service.recover_reserved_usage_records()
        assert recovered == 1

        async with TestSessionLocal() as session:
            record = await session.get(UsageRecord, ready_usage_id)
            assert record.status == "COMPLETED"
            assert record.completed_at is not None

        success("READY sessiya yozuvi COMPLETED bo'ldi")

        # 7. OPEN sessiyadagi yozuv o'zgarmaydi.
        async with TestSessionLocal() as session:
            record = await session.get(UsageRecord, open_usage_id)
            assert record.status == "RESERVED"
            assert record.completed_at is None

        success("OPEN sessiya yozuvi RESERVED holatida qoldi")

        # 8. Sessiyaga bog'lanmagan yozuv o'zgarmaydi.
        async with TestSessionLocal() as session:
            record = await session.get(UsageRecord, unbound_usage_id)
            assert record.status == "RESERVED"
            assert record.quiz_session_id is None

        success("Bog'lanmagan yozuv o'zgarmadi")

        # 9. FAILED va oldindan COMPLETED yozuvlar o'zgarmaydi.
        async with TestSessionLocal() as session:
            failed = await session.get(UsageRecord, failed_usage_id)
            completed = await session.get(UsageRecord, completed_usage_id)

            assert failed.status == "FAILED"
            assert completed.status == "COMPLETED"

        success("FAILED va COMPLETED yozuvlar saqlandi")

        # 10. Recovery qayta ishlatilganda yangi yozuv tiklanmaydi.
        recovered_again = await service.recover_reserved_usage_records()
        assert recovered_again == 0

        success("Takroriy recovery idempotent ishladi")

        print("\n--------------------------------")
        print(f"RECOVERY TEST NATIJASI: {passed}/10")
        print("SUBSCRIPTION RECOVERY: SUCCESS")
        print("--------------------------------")

    finally:
        service.AsyncSessionLocal = original_session_local
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
