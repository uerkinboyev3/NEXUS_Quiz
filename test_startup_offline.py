import unittest

from sqlalchemy import select, func, inspect
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

import bot
import app.database.database as database
import app.database.seed as core_seed
import app.database.subscription_seed as subscription_seed

from app.database.database import Base
from app.models import Role, Permission, RolePermission
from app.models.subscription import SubscriptionPlan


class StartupOfflineTest(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.original_engine = database.engine
        self.original_core_sessions = core_seed.AsyncSessionLocal
        self.original_subscription_sessions = subscription_seed.AsyncSessionLocal

        self.engine = create_async_engine(
            "sqlite+aiosqlite:///:memory:",
            echo=False,
        )

        self.sessions = async_sessionmaker(
            bind=self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

        database.engine = self.engine
        core_seed.AsyncSessionLocal = self.sessions
        subscription_seed.AsyncSessionLocal = self.sessions

    async def asyncTearDown(self):
        database.engine = self.original_engine
        core_seed.AsyncSessionLocal = self.original_core_sessions
        subscription_seed.AsyncSessionLocal = self.original_subscription_sessions
        await self.engine.dispose()

    async def test_complete_startup_sequence(self):
        # 1. Database jadvallarini yaratish.
        await bot.init_db()

        async with self.engine.connect() as connection:
            tables = await connection.run_sync(
                lambda conn: set(inspect(conn).get_table_names())
            )

        required_tables = set(Base.metadata.tables.keys())

        self.assertTrue(required_tables.issubset(tables))
        print("[PASS] Barcha database jadvallari yaratildi")

        # 2. Rollar va ruxsatlarni yaratish.
        await core_seed.seed_database()

        # 3. Obuna tariflarini yaratish.
        await subscription_seed.seed_subscription_plans()

        async with self.sessions() as session:
            roles = await session.scalar(
                select(func.count()).select_from(Role)
            )
            permissions = await session.scalar(
                select(func.count()).select_from(Permission)
            )
            role_permissions = await session.scalar(
                select(func.count()).select_from(RolePermission)
            )
            plans = await session.scalar(
                select(func.count()).select_from(SubscriptionPlan)
            )

            self.assertEqual(roles, len(core_seed.ROLES))
            self.assertEqual(permissions, len(core_seed.PERMISSIONS))
            self.assertGreater(role_permissions, 0)
            self.assertEqual(plans, len(subscription_seed.DEFAULT_PLANS))

            first_counts = (
                roles,
                permissions,
                role_permissions,
                plans,
            )

        print("[PASS] Rollar va ruxsatlar yaratildi")
        print(f"[PASS] {len(subscription_seed.DEFAULT_PLANS)} ta obuna tarifi yaratildi")

        # 4. Seed funksiyalarini takroran ishga tushiramiz.
        await core_seed.seed_database()
        await subscription_seed.seed_subscription_plans()

        async with self.sessions() as session:
            second_counts = (
                await session.scalar(select(func.count()).select_from(Role)),
                await session.scalar(select(func.count()).select_from(Permission)),
                await session.scalar(select(func.count()).select_from(RolePermission)),
                await session.scalar(select(func.count()).select_from(SubscriptionPlan)),
            )

        self.assertEqual(first_counts, second_counts)
        print("[PASS] Startup takrorlanganda dublikatlar yaratilmaydi")

        print("\nSTARTUP OFFLINE TEST: SUCCESS")


if __name__ == "__main__":
    unittest.main(verbosity=2)
