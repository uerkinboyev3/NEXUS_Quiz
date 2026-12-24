import asyncio

from app.database.database import engine
from app.services.subscription_service import (
    get_user_subscription,
    get_usage_summary,
)

TEST_TELEGRAM_ID = 123456789


async def main():
    try:
        plan = await get_user_subscription(TEST_TELEGRAM_ID)

        print("\n--- USER SUBSCRIPTION ---")
        print("Tarif:", plan.code)
        print("Nomi:", plan.name)
        print("Oylik limit:", plan.monthly_quiz_limit)
        print("Kunlik limit:", plan.daily_quiz_limit)

        summary = await get_usage_summary(TEST_TELEGRAM_ID)

        print("\n--- USAGE SUMMARY ---")
        for key, value in summary.items():
            print(f"{key}: {value}")

        print("\nUSER SUBSCRIPTION TEST: SUCCESS")

    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())

