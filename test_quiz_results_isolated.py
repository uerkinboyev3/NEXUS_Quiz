import asyncio
import tempfile
from pathlib import Path

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

import app.models
from app.database.database import Base
import app.services.quiz_tracking_service as tracking


async def main():
    with tempfile.TemporaryDirectory() as temp:
        db = Path(temp) / "test.db"
        engine = create_async_engine(
            f"sqlite+aiosqlite:///{db.as_posix()}"
        )
        Session = async_sessionmaker(
            engine, class_=AsyncSession, expire_on_commit=False
        )
        tracking.AsyncSessionLocal = Session

        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

            quiz_id = await tracking.create_quiz_session(
                900000000001, 900000000001,
                "Biologiya", "Hujayra testi"
            )

            await tracking.add_quiz_question(
                quiz_id, "poll-1", "Hujayra nima?",
                ["Organ", "Hujayra", "To'qima", "Tizim"],
                1, "Hujayra — tirik organizm birligi.", 1
            )

            await tracking.add_quiz_question(
                quiz_id, "poll-2", "DNK nima saqlaydi?",
                ["Irsiy axborot", "Suv", "Energiya", "Mineral"],
                0, "DNK irsiy axborotni saqlaydi.", 2
            )

            # TEST 1: Javobni saqlash va o'zgartirish
            await tracking.record_poll_answer(
                "poll-1", 900000000010, "Test User", [0]
            )
            await tracking.record_poll_answer(
                "poll-1", 900000000010, "Test User", [1]
            )
            print("TEST 1: Javobni saqlash va o'zgartirish: OK")

            # TEST 2: Ikkinchi savolga noto'g'ri javob
            await tracking.record_poll_answer(
                "poll-2", 900000000010, "Test User", [2]
            )

            result = await tracking.finish_quiz_attempt(
                quiz_id, 900000000010
            )
            assert result["correct_answers"] == 1
            assert result["incorrect_answers"] == 1
            assert result["unanswered_answers"] == 0
            assert result["score_percent"] == 50.0
            print("TEST 2: Ball va foiz hisobi: OK")

            # TEST 3: Noto'g'ri ID boshqa testni yakunlamaydi
            wrong = await tracking.finish_quiz_attempt(
                quiz_id + 999, 900000000010
            )
            assert wrong is None
            print("TEST 3: Noto'g'ri Test ID himoyasi: OK")

            # TEST 4: Takroriy finish natijani o'zgartirmaydi
            again = await tracking.finish_quiz_attempt(
                quiz_id, 900000000010
            )
            assert again["score_percent"] == 50.0
            print("TEST 3: Takroriy finish himoyasi: OK")

            # TEST 4: Yakunlangan testga yangi javob kiritilmaydi
            changed = await tracking.record_poll_answer(
                "poll-1", 900000000010, "Test User", [0]
            )
            assert changed is False
            print("TEST 4: Yakunlangan natija himoyasi: OK")

            # TEST 5: Boshqa foydalanuvchining natijasi alohida
            await tracking.record_poll_answer(
                "poll-1", 900000000011, "Second User", [1]
            )
            second = await tracking.finish_quiz_attempt(
                quiz_id, 900000000011
            )
            assert second["correct_answers"] == 1
            assert second["unanswered_answers"] == 1

            history1 = await tracking.get_user_history(900000000010)
            history2 = await tracking.get_user_history(900000000011)
            assert len(history1) == 1 and len(history2) == 1
            print("TEST 5: Shaxsiy tarix va foydalanuvchilar ajratilishi: OK")

            # TEST 6: Natijalar va reyting
            results = await tracking.get_user_results(900000000010)
            ranking = await tracking.get_leaderboard()
            assert len(results) == 1
            assert results[0]["subject"] == "Biologiya"
            assert len(ranking) == 2
            assert "user_telegram_id" not in ranking[0]
            print("TEST 6: Natijalar va reyting: OK")

            print("\nBARCHA 6 TA TEST MUVAFFAQIYATLI!")

        finally:
            await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
