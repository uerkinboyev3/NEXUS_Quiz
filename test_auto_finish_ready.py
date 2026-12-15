import asyncio
import tempfile
from pathlib import Path

import app.models
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.database.database import Base
import app.services.quiz_tracking_service as tracking


async def main():
    with tempfile.TemporaryDirectory(prefix="nexus_auto_test_") as temp:
        db_path = Path(temp) / "auto_test.db"
        engine = create_async_engine(
            f"sqlite+aiosqlite:///{db_path.as_posix()}"
        )
        TestSession = async_sessionmaker(
            engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
        tracking.AsyncSessionLocal = TestSession

        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

            quiz_id = await tracking.create_quiz_session(
                900000000001, 900000000001,
                "Biologiya", "Avtomatik yakunlash testi"
            )

            await tracking.add_quiz_question(
                quiz_id, "auto-test-1", "Hujayra nima?",
                ["Organ", "Hujayra", "To'qima", "Tizim"],
                1, "Hujayra — tirik organizm birligi.", 1
            )
            await tracking.add_quiz_question(
                quiz_id, "auto-test-2", "DNK nima saqlaydi?",
                ["Irsiy axborot", "Suv", "Energiya", "Mineral"],
                0, "DNK irsiy axborotni saqlaydi.", 2
            )

            # PollAnswer javoblari quiz READY bo'lishidan oldin kelishi mumkin.
            await tracking.record_poll_answer(
                "auto-test-1", 900000000010, "Test User", [1]
            )
            await tracking.record_poll_answer(
                "auto-test-2", 900000000010, "Test User", [0]
            )

            print("TEST 1: Telegram javoblari saqlandi: OK")

            await tracking.mark_quiz_session_ready(quiz_id)

            completed = await tracking.get_completed_attempt_users(quiz_id)
            assert 900000000010 in completed

            print("TEST 2: READY bo'lganda tugallangan urinish topildi: OK")

            result = await tracking.finish_quiz_attempt(
                quiz_id, 900000000010
            )
            assert result["correct_answers"] == 2
            assert result["score_percent"] == 100.0

            print("TEST 3: Avtomatik yakunlash natijasi: OK")

            # Boshqa foydalanuvchi READY bo'lgan quizni keyinroq tugatadi.
            await tracking.record_poll_answer(
                "auto-test-1", 900000000011, "Second User", [1]
            )

            progress1 = await tracking.get_attempt_progress(
                quiz_id, 900000000011
            )
            assert progress1["answered"] == 1
            assert progress1["total"] == 2

            print("TEST 4: Oxirgi javobdan oldin test ochiq: OK")

            await tracking.record_poll_answer(
                "auto-test-2", 900000000011, "Second User", [2]
            )

            progress2 = await tracking.get_attempt_progress(
                quiz_id, 900000000011
            )
            assert progress2["answered"] == progress2["total"] == 2
            assert progress2["quiz_status"] == "READY"

            result2 = await tracking.finish_quiz_attempt(
                quiz_id, 900000000011
            )
            assert result2["correct_answers"] == 1
            assert result2["incorrect_answers"] == 1
            assert result2["score_percent"] == 50.0

            print("TEST 5: Oxirgi javobdan so'ng yakunlash sharti: OK")
            print("\nBARCHA 5 TA AUTO-FINISH TEST MUVAFFAQIYATLI!")

        finally:
            await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
