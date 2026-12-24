
import asyncio
import uuid

from app.database.database import init_db, engine
from app.database.database import AsyncSessionLocal
from app.models.user import User
from app.models.subscription import SubscriptionPlan
from app.services.subscription_service import (
    get_user_subscription,
    get_usage_summary,
)


async def main():
    try:
        await init_db()

        async with AsyncSessionLocal() as session:
            user = await session.scalar(
                __import__("sqlalchemy").select(User).where(
                    User.telegram_id == 0
                )
            )

            if user is None:
                print("TEST USER: NOT FOUND")
                print("Hozircha faqat tariflar tekshiriladi.")

            plans = (
                await session.execute(
                    __import__("sqlalchemy").select(
                        SubscriptionPlan
                    ).order_by(SubscriptionPlan.id)
                )
            ).scalars().all()

            print("\n--- SUBSCRIPTION PLANS ---")

            for plan in plans:
                print(
                    f"{plan.code} | "
                    f"{plan.name} | "
                    f"Faol: {plan.is_active} | "
                    f"Oylik limit: {plan.monthly_quiz_limit} | "
                    f"Kunlik limit: {plan.daily_quiz_limit} | "
                    f"Max savol: {plan.max_questions_per_quiz}"
                )

            print("\nPLAN COUNT:", len(plans))

        print("\nSUBSCRIPTION DATABASE TEST: SUCCESS")

    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
