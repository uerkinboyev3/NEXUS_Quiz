import asyncio
import tempfile
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

import app.database.init_db
from app.database.database import Base
from app.models.user import User
from app.models.subscription import SubscriptionPlan, UsageRecord
import app.services.subscription_service as service


async def main():
    original = service.AsyncSessionLocal
    passed = False

    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = Path(temp_dir) / "concurrency.db"
        url = URL.create(
            "sqlite+aiosqlite",
            database=str(db_path),
        )
        engine = create_async_engine(url, echo=False)
        sessions = async_sessionmaker(
            bind=engine,
            expire_on_commit=False,
        )
        service.AsyncSessionLocal = sessions

        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            async with sessions() as session:
                plan = SubscriptionPlan(
                    code="FREE",
                    name="Concurrency Test",
                    description="Temporary test plan",
                    is_active=True,
                    monthly_quiz_limit=0,
                    daily_quiz_limit=10,
                    monthly_generation_limit=10,
                    max_questions_per_quiz=10,
                    max_source_characters=10000,
                    price_minor_units=0,
                    currency="UZS",
                )
                user = User(
                    telegram_id=777000999,
                    full_name="Concurrency Test",
                    role="USER",
                    is_active=True,
                )
                session.add_all([plan, user])
                await session.commit()

            async def reserve(key):
                return await service.reserve_quiz_generation(
                    telegram_id=777000999,
                    requested_questions=6,
                    source_characters=1000,
                    idempotency_key=key,
                )

            results = await asyncio.gather(
                reserve("concurrent-request-A"),
                reserve("concurrent-request-B"),
                return_exceptions=True,
            )

            successes = [
                item for item in results
                if not isinstance(item, BaseException)
            ]
            limits = [
                item for item in results
                if isinstance(item, service.SubscriptionLimitError)
            ]
            unexpected = [
                item for item in results
                if isinstance(item, BaseException)
                and not isinstance(item, service.SubscriptionLimitError)
            ]

            print("===== PARALLEL RESERVATION TEST =====")
            for index, item in enumerate(results, 1):
                print(f"Request {index}: {type(item).__name__}: {item}")

            assert len(successes) == 1, (
                f"1 ta muvaffaqiyat kutilgan, topildi: {len(successes)}"
            )
            assert len(limits) == 1, (
                f"1 ta limit xatosi kutilgan, topildi: {len(limits)}"
            )
            assert not unexpected, f"Kutilmagan xatolar: {unexpected}"

            async with sessions() as session:
                records = list(
                    (await session.scalars(select(UsageRecord))).all()
                )

            assert len(records) == 1, (
                f"DB'da 1 ta yozuv kutilgan, topildi: {len(records)}"
            )
            assert records[0].status == "RESERVED"
            assert records[0].requested_questions == 6

            print("[PASS] Faqat bitta parallel rezervatsiya qabul qilindi")
            print("[PASS] Ikkinchi so'rov limit sabab rad etildi")
            print("[PASS] DB'da faqat 6 ta savol band qilindi")
            print("RESULT: SUCCESS")
            passed = True

        finally:
            service.AsyncSessionLocal = original
            await engine.dispose()

    if not passed:
        raise AssertionError("Concurrency test muvaffaqiyatsiz")


if __name__ == "__main__":
    asyncio.run(main())
