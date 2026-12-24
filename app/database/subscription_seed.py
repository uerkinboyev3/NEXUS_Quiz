
from sqlalchemy import select

from app.database.database import AsyncSessionLocal
from app.models.subscription import SubscriptionPlan, SubscriptionPlanVariant


# Limitlar va narxlar keyinchalik loyiha egasi tomonidan belgilanadi.
DEFAULT_PLANS = [
    {
        "code": "FREE",
        "name": "Free",
        "description": "Boshlang'ich bepul tarif.",
        "monthly_quiz_limit": 0,
        "daily_quiz_limit": None,
        "monthly_generation_limit": 25,
        "max_questions_per_quiz": 10,
        "max_source_characters": 10000,
        "price_minor_units": None,
        "currency": "UZS",
    },
    {
        "code": "STANDARD",
        "name": "Standard",
        "description": "Standart obuna tarifi.",
        "monthly_quiz_limit": 0,
        "daily_quiz_limit": None,
        "monthly_generation_limit": 300,
        "max_questions_per_quiz": 20,
        "max_source_characters": 10000,
        "price_minor_units": None,
        "currency": "UZS",
    },
    {
        "code": "PRO",
        "name": "Pro",
        "description": "Kengaytirilgan obuna tarifi.",
        "monthly_quiz_limit": 0,
        "daily_quiz_limit": None,
        "monthly_generation_limit": 1250,
        "max_questions_per_quiz": 50,
        "max_source_characters": 10000,
        "price_minor_units": None,
        "currency": "UZS",
    },
    {
        "code": "BUSINESS",
        "name": "Business",
        "description": "Biznes va ta'lim markazlari uchun tarif.",
        "monthly_quiz_limit": 0,
        "daily_quiz_limit": None,
        "monthly_generation_limit": 3500,
        "max_questions_per_quiz": 100,
        "max_source_characters": 10000,
        "price_minor_units": None,
        "currency": "UZS",
    },
    {
        "code": "SUPER",
        "name": "Super",
        "description": "SUPER obuna tarifi.",
        "monthly_quiz_limit": 0,
        "daily_quiz_limit": None,
        "monthly_generation_limit": None,
        "max_questions_per_quiz": 100,
        "max_source_characters": 10000,
        "price_minor_units": None,
        "currency": "UZS",
    },
]


async def seed_subscription_plans():
    created_count = 0

    async with AsyncSessionLocal() as session:
        for plan_data in DEFAULT_PLANS:
            result = await session.execute(
                select(SubscriptionPlan).where(
                    SubscriptionPlan.code == plan_data["code"]
                )
            )

            existing_plan = result.scalar_one_or_none()

            if existing_plan is None:
                session.add(SubscriptionPlan(**plan_data))
                created_count += 1
            # Mavjud tariflar o'zgartirilmaydi.
            # Narx va limitlarni loyiha egasi alohida boshqaradi.

        await session.flush()

        # Pullik tariflar uchun muddat variantlari.
        # Mavjud variantlarning narxi va sozlamalari o'zgartirilmaydi.
        for plan_code in ("STANDARD", "PRO", "SUPER"):
            result = await session.execute(
                select(SubscriptionPlan).where(
                    SubscriptionPlan.code == plan_code
                )
            )
            plan = result.scalar_one_or_none()

            if plan is None:
                raise RuntimeError(
                    f"{plan_code} tarifi topilmadi."
                )

            for duration in (1, 3, 6, 12):
                result = await session.execute(
                    select(SubscriptionPlanVariant).where(
                        SubscriptionPlanVariant.plan_id == plan.id,
                        SubscriptionPlanVariant.duration_months == duration,
                    )
                )
                existing_variant = result.scalar_one_or_none()

                if existing_variant is None:
                    session.add(
                        SubscriptionPlanVariant(
                            plan_id=plan.id,
                            duration_months=duration,
                            price_minor_units=None,
                            currency="UZS",
                            is_active=True,
                        )
                    )

        await session.commit()

    print(
        f"Obuna tariflari tekshirildi. "
        f"Yangi yaratilgan tariflar: {created_count}"
    )
