import asyncio
import tempfile
from pathlib import Path

import app.models
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.database.database import Base
import app.services.quiz_tracking_service as tracking


async def main():
    with tempfile.TemporaryDirectory() as temp:
        db_path = Path(temp) / "delivery_recovery.db"
        engine = create_async_engine(
            f"sqlite+aiosqlite:///{db_path.as_posix()}"
        )
        TestSession = async_sessionmaker(
            engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
        original_session = tracking.AsyncSessionLocal
        tracking.AsyncSessionLocal = TestSession

        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

            # TEST 1: Kutilgan savollar to'liq bo'lmasa READY bo'lmaydi.
            quiz1 = await tracking.create_quiz_session(
                900000000001, 900000000001,
                "Biologiya", "Incomplete delivery"
            )
            await tracking.add_quiz_question(
                quiz1, "recovery-poll-1", "Hujayra nima?",
                ["A", "B", "C", "D"], 1, "Izoh", 1
            )

            ready = await tracking.mark_quiz_session_ready(
                quiz1, expected_questions=2
            )
            assert ready is False
            print("TEST 1: To'liq bo'lmagan test READY bo'lmadi: OK")

            # TEST 2: Bitta poll yuborilgan sessiya PARTIAL bo'ladi.
            failed = await tracking.mark_quiz_session_failed(
                quiz1, telegram_sent_count=1
            )
            assert failed is True

            progress = await tracking.get_attempt_progress(
                quiz1, 900000000010
            )
            assert progress is None

            answer = await tracking.record_poll_answer(
                "recovery-poll-1", 900000000010, "Test User", [1]
            )
            assert answer is False
            print("TEST 2: PARTIAL sessiya javob qabul qilmadi: OK")

            # TEST 3: Hech qanday poll yuborilmagan sessiya FAILED bo'ladi.
            quiz2 = await tracking.create_quiz_session(
                900000000002, 900000000002,
                "Matematika", "Failed delivery"
            )
            assert await tracking.mark_quiz_session_failed(quiz2, 0)
            answer = await tracking.record_poll_answer(
                "unknown-poll", 900000000010, "Test User", [0]
            )
            assert answer is False
            print("TEST 3: Yuborilmagan sessiya FAILED bo'ldi: OK")

            # TEST 4: To'liq saqlangan test READY bo'ladi.
            quiz3 = await tracking.create_quiz_session(
                900000000003, 900000000003,
                "Biologiya", "Complete delivery"
            )
            await tracking.add_quiz_question(
                quiz3, "recovery-poll-3a", "Savol 1?",
                ["A", "B", "C", "D"], 0, "Izoh", 1
            )
            await tracking.add_quiz_question(
                quiz3, "recovery-poll-3b", "Savol 2?",
                ["A", "B", "C", "D"], 1, "Izoh", 2
            )

            ready = await tracking.mark_quiz_session_ready(
                quiz3, expected_questions=2
            )
            assert ready is True
            print("TEST 4: To'liq test READY bo'ldi: OK")

            # TEST 5: READY sessiyani FAILED qilish mumkin emas.
            failed = await tracking.mark_quiz_session_failed(
                quiz3, telegram_sent_count=2
            )
            assert failed is False
            print("TEST 5: READY sessiya himoyasi: OK")

            # TEST 6: READY sessiya javoblarni qabul qiladi.
            answer = await tracking.record_poll_answer(
                "recovery-poll-3a", 900000000020, "Valid User", [0]
            )
            assert answer == quiz3
            print("TEST 6: READY sessiya javob qabul qildi: OK")

            print("\\nBARCHA 6 TA RECOVERY TEST MUVAFFAQIYATLI!")

        finally:
            tracking.AsyncSessionLocal = original_session
            await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
