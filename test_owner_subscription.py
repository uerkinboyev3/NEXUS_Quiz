import asyncio

from app.core.settings import OWNER_TELEGRAM_ID
from app.database.database import engine
from app.services.subscription_service import (
    reserve_quiz_generation,
)


async def main():
    try:
        result = await reserve_quiz_generation(
            telegram_id=OWNER_TELEGRAM_ID,
            requested_questions=10,
            source_characters=1000,
            idempotency_key="owner-test-check-001",
        )

        print("\n--- OWNER SUBSCRIPTION TEST ---")
        print("Tarif:", result.plan_code)
        print("Tarif nomi:", result.plan_name)
        print("Owner bypass:", result.owner_bypass)
        print("Usage record:", result.usage_record_id)

        assert result.owner_bypass is True
        assert result.usage_record_id is None

        print("\nOWNER SUBSCRIPTION TEST: SUCCESS")

    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())