import asyncio

from app.database.database import engine, init_db, Base
from app.models import (
    User,
    Role,
    Permission,
    RolePermission,
    UserPermission,
    ApprovalRequest,
    AuditLog,
    QuizSession,
    QuizQuestion,
    QuizAttempt,
    QuizAnswer,
    SubscriptionPlan,
    SubscriptionPlanVariant,
    UserSubscription,
    UsageRecord,
    PaymentTransaction,
)


async def main():
    await init_db()

    print("NEXUS Quiz ma'lumotlar bazasi tekshirildi!")
    print("UserPermission modeli ro'yxatdan o'tkazildi.")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
