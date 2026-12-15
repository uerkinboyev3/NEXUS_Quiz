import asyncio
import tempfile
from pathlib import Path

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

import app.models

from app.database.database import Base
from app.models.role import Role
from app.models.user import User
import app.services.telegram_registration_service as registration


async def main():
    with tempfile.TemporaryDirectory(prefix="nexus_register_") as temp:
        db_path = Path(temp) / "registration_test.db"

        engine = create_async_engine(
            f"sqlite+aiosqlite:///{db_path.as_posix()}"
        )

        TestSession = async_sessionmaker(
            engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

        registration.AsyncSessionLocal = TestSession

        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            async with TestSession() as session:
                session.add_all([
                    Role(name="USER", description="User", is_system=True),
                    Role(name="ADMIN", description="Admin", is_system=True),
                    Role(name="CO_OWNER", description="Co-owner", is_system=True),
                    Role(name="PRIMARY_OWNER", description="Owner", is_system=True),
                ])
                await session.commit()

            # 1. Yangi foydalanuvchini yaratish.
            result = await registration.register_user(
                900000000010, "Test User", "test_user"
            )
            assert result == "created"

            # 2. Takroriy /start yangi yozuv yaratmasligi.
            result = await registration.register_user(
                900000000010, "Updated Test User", "updated_user"
            )
            assert result == "updated"

            async with TestSession() as session:
                user = await session.scalar(
                    select(User).where(User.telegram_id == 900000000010)
                )
                count = await session.scalar(
                    select(func.count()).select_from(User).where(
                        User.telegram_id == 900000000010
                    )
                )

                assert count == 1
                assert user.role == "USER"
                assert user.full_name == "Updated Test User"
                assert user.username == "updated_user"

            print("TEST 1: Yangi foydalanuvchini ro'yxatdan o'tkazish: OK")
            print("TEST 2: Takroriy /start dublikat yaratmaydi: OK")

            # 3. Mavjud ADMIN roli saqlanishi.
            async with TestSession() as session:
                admin_role = await session.scalar(
                    select(Role).where(Role.name == "ADMIN")
                )
                session.add(User(
                    telegram_id=900000000011,
                    full_name="Test Admin",
                    role="ADMIN",
                    role_id=admin_role.id,
                    is_active=True,
                ))
                await session.commit()

            await registration.register_user(
                900000000011, "Updated Admin", "admin_user"
            )

            async with TestSession() as session:
                admin = await session.scalar(
                    select(User).where(User.telegram_id == 900000000011)
                )
                assert admin.role == "ADMIN"
                assert admin.full_name == "Updated Admin"

            print("TEST 3: Mavjud ADMIN roli saqlanadi: OK")

            # 4. Faolsiz hisob avtomatik faollashtirilmaydi.
            async with TestSession() as session:
                user_role = await session.scalar(
                    select(Role).where(Role.name == "USER")
                )
                session.add(User(
                    telegram_id=900000000012,
                    full_name="Inactive User",
                    role="USER",
                    role_id=user_role.id,
                    is_active=False,
                ))
                await session.commit()

            await registration.register_user(
                900000000012, "Updated Inactive User"
            )

            async with TestSession() as session:
                inactive = await session.scalar(
                    select(User).where(User.telegram_id == 900000000012)
                )
                assert inactive.is_active is False

            print("TEST 4: Faolsiz hisob faolsizligicha qoladi: OK")
            print("\nBARCHA 4 TA REGISTRATION TEST MUVAFFAQIYATLI!")

        finally:
            await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
