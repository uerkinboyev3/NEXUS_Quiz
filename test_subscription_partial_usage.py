import asyncio
from datetime import datetime, timedelta, timezone
import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

import app.database.init_db
from app.database.database import Base
from app.models.user import User
from app.models.subscription import SubscriptionPlan, UsageRecord
from app.models.quiz_tracking import QuizSession, QuizQuestion
import app.services.subscription_service as service


TELEGRAM_ID = 777000333


async def main():
    original_session_local = service.AsyncSessionLocal
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    TestSessionLocal = async_sessionmaker(
        engine, expire_on_commit=False
    )
    service.AsyncSessionLocal = TestSessionLocal

    passed = 0

    def success(message):
        nonlocal passed
        passed += 1
        print(f"[PASS] {message}")

    now = datetime.now(timezone.utc).replace(tzinfo=None)

    def make_usage(user_id, key, requested, session_id=None):
        return UsageRecord(
            user_id=user_id,
            subscription_id=None,
            operation_type="QUIZ_GENERATION",
            status="RESERVED",
            period_start=now - timedelta(days=1),
            period_end=now + timedelta(days=30),
            quiz_session_id=session_id,
            idempotency_key=key,
            requested_questions=requested,
            consumed_questions=0,
        )

    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with TestSessionLocal() as session:
            user = User(
                telegram_id=TELEGRAM_ID,
                full_name="Partial Usage Test",
                role="USER",
                is_active=True,
            )
            plan = SubscriptionPlan(
                code="FREE",
                name="Free Test",
                description="Partial usage test",
                is_active=True,
                monthly_quiz_limit=100,
                daily_quiz_limit=100,
                monthly_generation_limit=100,
                max_questions_per_quiz=100,
                max_source_characters=100000,
                price_minor_units=0,
                currency="UZS",
            )
            session.add_all([user, plan])
            await session.flush()

            full_session = QuizSession(
                creator_telegram_id=TELEGRAM_ID,
                chat_id=TELEGRAM_ID,
                subject="Full delivery",
                status="READY",
                total_questions=20,
            )
            partial_session = QuizSession(
                creator_telegram_id=TELEGRAM_ID,
                chat_id=TELEGRAM_ID,
                subject="Partial delivery",
                status="PARTIAL",
                total_questions=20,
            )
            zero_session = QuizSession(
                creator_telegram_id=TELEGRAM_ID,
                chat_id=TELEGRAM_ID,
                subject="Zero delivery",
                status="FAILED",
                total_questions=20,
            )
            recovery_ready_session = QuizSession(
                creator_telegram_id=TELEGRAM_ID,
                chat_id=TELEGRAM_ID,
                subject="Recovery READY",
                status="READY",
                total_questions=3,
            )
            recovery_partial_session = QuizSession(
                creator_telegram_id=TELEGRAM_ID,
                chat_id=TELEGRAM_ID,
                subject="Recovery PARTIAL",
                status="PARTIAL",
                total_questions=5,
            )

            session.add_all([
                full_session,
                partial_session,
                zero_session,
                recovery_ready_session,
                recovery_partial_session,
            ])
            await session.flush()

            full_usage = make_usage(
                user.id, "partial-test-full", 20, full_session.id
            )
            partial_usage = make_usage(
                user.id, "partial-test-seven", 20, partial_session.id
            )
            zero_usage = make_usage(
                user.id, "partial-test-zero", 20, zero_session.id
            )
            ready_recovery_usage = make_usage(
                user.id, "partial-test-recovery-ready",
                3, recovery_ready_session.id
            )
            partial_recovery_usage = make_usage(
                user.id, "partial-test-recovery-partial",
                5, recovery_partial_session.id
            )
            reserved_usage = make_usage(
                user.id, "partial-test-reserved", 5
            )

            session.add_all([
                full_usage,
                partial_usage,
                zero_usage,
                ready_recovery_usage,
                partial_recovery_usage,
                reserved_usage,
            ])
            await session.flush()

            for index in range(2):
                session.add(
                    QuizQuestion(
                        session_id=recovery_partial_session.id,
                        poll_id=f"partial-recovery-poll-{index}",
                        question_text=f"Recovery question {index + 1}",
                        options_json=json.dumps(
                            ["A", "B", "C", "D"]
                        ),
                        correct_option_id=0,
                        explanation="Test",
                        position=index + 1,
                    )
                )

            ids = {
                "user": user.id,
                "full": full_usage.id,
                "partial": partial_usage.id,
                "zero": zero_usage.id,
                "ready_recovery": ready_recovery_usage.id,
                "partial_recovery": partial_recovery_usage.id,
                "reserved": reserved_usage.id,
                "ready_session": recovery_ready_session.id,
                "partial_session": recovery_partial_session.id,
            }
            await session.commit()

        print("\n--- PARTIAL USAGE FINALIZATION ---")

        # 1. To'liq yuborish: 20/20.
        await service.finalize_usage_with_consumption(
            ids["full"], ids["ready_session"], 20
        )
        async with TestSessionLocal() as session:
            record = await session.get(UsageRecord, ids["full"])
            assert record.status == "COMPLETED"
            assert record.consumed_questions == 20
        success("20/20 -> COMPLETED, consumed=20")

        # 2. Qisman yuborish: 7/20.
        await service.finalize_usage_with_consumption(
            ids["partial"], ids["partial_session"], 7
        )
        async with TestSessionLocal() as session:
            record = await session.get(UsageRecord, ids["partial"])
            assert record.status == "COMPLETED"
            assert record.consumed_questions == 7
        success("7/20 -> COMPLETED, consumed=7")

        # 3. Hech narsa yuborilmagan: 0/20.
        await service.finalize_usage_with_consumption(
            ids["zero"], ids["zero"], 0
        )
        async with TestSessionLocal() as session:
            record = await session.get(UsageRecord, ids["zero"])
            assert record.status == "FAILED"
            assert record.consumed_questions == 0
        success("0/20 -> FAILED, consumed=0")

        # 4. Aynan bir xil natija bilan takroriy finalization.
        await service.finalize_usage_with_consumption(
            ids["partial"], ids["partial_session"], 7
        )
        success("Bir xil finalization idempotent")

        # 5. Boshqa sarf soni bilan qayta yakunlash rad etiladi.
        try:
            await service.finalize_usage_with_consumption(
                ids["partial"], ids["partial_session"], 8
            )
        except service.SubscriptionError:
            success("Yakunlangan yozuvni boshqa qiymat bilan o'zgartirish rad etildi")
        else:
            raise AssertionError("SubscriptionError kutilgan edi.")

        # 6. So'ralgan son limitni band qiladi, yakunlanganlar
        # esa faqat consumed_questions bo'yicha hisoblanadi.
        summary = await service.get_usage_summary(TELEGRAM_ID)
        expected_used = 20 + 7 + 3 + 5 + 5
        assert summary["monthly_used"] == expected_used, summary
        success("Limit hisobi: COMPLETED 20+7, RESERVED 5+3+5 = 40")

        print("\n--- PARTIAL RECOVERY ---")

        # 7. READY recovery to'liq requested_questions hisoblaydi.
        # 8. PARTIAL recovery faqat DBdagi 2 ta savolni hisoblaydi.
        recovered = await service.recover_reserved_usage_records()
        assert recovered == 2, recovered

        async with TestSessionLocal() as session:
            ready_record = await session.get(
                UsageRecord, ids["ready_recovery"]
            )
            partial_record = await session.get(
                UsageRecord, ids["partial_recovery"]
            )

            assert ready_record.status == "COMPLETED"
            assert ready_record.consumed_questions == 3

            assert partial_record.status == "COMPLETED"
            assert partial_record.consumed_questions == 2

        success("READY recovery -> 3/3")
        success("PARTIAL recovery -> DBdagi 2/5")

        # 9. Takroriy recovery yangi yozuvlarni o'zgartirmaydi.
        recovered_again = await service.recover_reserved_usage_records()
        assert recovered_again == 0
        success("Takroriy recovery idempotent")

        print("\n--------------------------------")
        print(f"PARTIAL USAGE TEST: {passed}/9")
        print("PARTIAL USAGE: SUCCESS")
        print("--------------------------------")

    finally:
        service.AsyncSessionLocal = original_session_local
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())

