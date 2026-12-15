import asyncio
import tempfile
from pathlib import Path

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import (
    create_async_engine,
    async_sessionmaker,
    AsyncSession,
)

import app.models

from app.database.database import Base
from app.core.settings import OWNER_TELEGRAM_ID
from app.models.user import User
from app.models.role import Role
from app.models.permission import Permission
from app.models.user_permission import UserPermission
from app.models.audit_log import AuditLog

import app.services.admin_management_service as admin_service
import app.services.co_owner_service as co_owner_service


async def main():
    owner_id = OWNER_TELEGRAM_ID

    ids = {
        "admin": 910000000101,
        "inactive_admin": 910000000102,
        "wrong_admin": 910000000103,
        "remove_admin": 910000000104,
        "co_owner": 910000000105,
        "inactive_co_owner": 910000000106,
        "wrong_co_owner": 910000000107,
        "remove_co_owner": 910000000108,
        "unauthorized": 910000000109,
    }

    assert owner_id not in ids.values(), "Test ID Owner ID bilan to'qnashdi!"

    with tempfile.TemporaryDirectory(prefix="nexus_roles_test_") as temp:
        db_path = Path(temp) / "roles_test.db"

        engine = create_async_engine(
            f"sqlite+aiosqlite:///{db_path.as_posix()}",
            echo=False,
        )

        TestSession = async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

        # Servislarning DB sessiyasini vaqtinchalik bazaga yo'naltiramiz.
        admin_service.AsyncSessionLocal = TestSession
        co_owner_service.AsyncSessionLocal = TestSession

        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            async with TestSession() as session:
                roles = {
                    name: Role(
                        name=name,
                        description="Isolated test role",
                        is_system=True,
                    )
                    for name in (
                        "PRIMARY_OWNER",
                        "ADMIN",
                        "CO_OWNER",
                        "USER",
                    )
                }

                session.add_all(list(roles.values()))

                permission = Permission(
                    code="TEST_PERMISSION",
                    description="Test individual permission",
                )
                session.add(permission)

                await session.commit()

                role_ids = {
                    name: role.id for name, role in roles.items()
                }
                permission_id = permission.id

            async def create_user(
                telegram_id,
                role_name,
                active=True,
                role_id=None,
                with_permission=False,
            ):
                async with TestSession() as session:
                    user = User(
                        telegram_id=telegram_id,
                        full_name="Test User",
                        role=role_name,
                        role_id=(
                            role_ids[role_name]
                            if role_id is None
                            else role_id
                        ),
                        is_active=active,
                    )
                    session.add(user)
                    await session.flush()

                    if with_permission:
                        session.add(
                            UserPermission(
                                user_id=user.id,
                                permission_id=permission_id,
                                mode="ON",
                            )
                        )

                    await session.commit()
                    return user.id

            async def get_user(telegram_id):
                async with TestSession() as session:
                    return await session.scalar(
                        select(User).where(
                            User.telegram_id == telegram_id
                        )
                    )

            async def permission_count(user_id):
                async with TestSession() as session:
                    return await session.scalar(
                        select(func.count()).select_from(
                            UserPermission
                        ).where(
                            UserPermission.user_id == user_id
                        )
                    )

            # TEST 1: Owner yangi Admin tayinlaydi.
            await admin_service.add_admin(
                owner_id, ids["admin"], "Test Admin"
            )

            user = await get_user(ids["admin"])
            assert user.role == "ADMIN"
            assert user.role_id == role_ids["ADMIN"]
            assert user.is_active is True

            print("TEST 1: Admin tayinlash: OK")

            # TEST 2: Faol bo'lmagan hisobga Admin berilmaydi.
            await create_user(
                ids["inactive_admin"], "USER", active=False
            )

            denied = False
            try:
                await admin_service.add_admin(
                    owner_id, ids["inactive_admin"], "Inactive"
                )
            except PermissionError:
                denied = True

            assert denied
            print("TEST 2: Faol bo'lmagan hisob bloklandi: OK")

            # TEST 3: Noto'g'ri role_id bilan Admin berilmaydi.
            await create_user(
                ids["wrong_admin"],
                "USER",
                role_id=role_ids["CO_OWNER"],
            )

            denied = False
            try:
                await admin_service.add_admin(
                    owner_id, ids["wrong_admin"], "Wrong Role"
                )
            except PermissionError:
                denied = True

            assert denied
            print("TEST 3: Noto'g'ri Admin role_id bloklandi: OK")

            # TEST 4: Admin olib tashlanadi va individual ruxsatlari o'chadi.
            admin_user_id = await create_user(
                ids["remove_admin"],
                "ADMIN",
                with_permission=True,
            )

            await admin_service.remove_admin(
                owner_id, ids["remove_admin"]
            )

            user = await get_user(ids["remove_admin"])
            assert user.role == "USER"
            assert user.role_id == role_ids["USER"]
            assert await permission_count(admin_user_id) == 0

            print("TEST 4: Admin bekor qilindi, ruxsatlar o'chdi: OK")

            # TEST 5: Owner bo'lmagan shaxs Admin tayinlay olmaydi.
            denied = False
            try:
                await admin_service.add_admin(
                    ids["unauthorized"], 910000000110, "Unauthorized"
                )
            except PermissionError:
                denied = True

            assert denied
            print("TEST 5: Ruxsatsiz Admin tayinlash bloklandi: OK")

            # TEST 6: Owner hisobini Admin qilib bo'lmaydi.
            denied = False
            try:
                await admin_service.add_admin(
                    owner_id, owner_id, "Owner"
                )
            except ValueError:
                denied = True

            assert denied
            print("TEST 6: Owner hisobini o'zgartirish bloklandi: OK")

            # TEST 7: Owner yangi Co-owner tayinlaydi.
            await co_owner_service.set_co_owner(
                owner_id, ids["co_owner"], "Test Co-owner"
            )

            user = await get_user(ids["co_owner"])
            assert user.role == "CO_OWNER"
            assert user.role_id == role_ids["CO_OWNER"]
            assert user.is_active is True

            print("TEST 7: Co-owner tayinlash: OK")

            # TEST 8: Faol bo'lmagan hisobga Co-owner berilmaydi.
            await create_user(
                ids["inactive_co_owner"], "USER", active=False
            )

            denied = False
            try:
                await co_owner_service.set_co_owner(
                    owner_id,
                    ids["inactive_co_owner"],
                    "Inactive",
                )
            except PermissionError:
                denied = True

            assert denied
            print("TEST 8: Faol bo'lmagan Co-owner bloklandi: OK")

            # TEST 9: Noto'g'ri role_id bilan Co-owner berilmaydi.
            await create_user(
                ids["wrong_co_owner"],
                "USER",
                role_id=role_ids["ADMIN"],
            )

            denied = False
            try:
                await co_owner_service.set_co_owner(
                    owner_id,
                    ids["wrong_co_owner"],
                    "Wrong Role",
                )
            except PermissionError:
                denied = True

            assert denied
            print("TEST 9: Noto'g'ri Co-owner role_id bloklandi: OK")

            # TEST 10: Co-owner olib tashlanadi va ruxsatlari o'chadi.
            co_owner_user_id = await create_user(
                ids["remove_co_owner"],
                "CO_OWNER",
                with_permission=True,
            )

            await co_owner_service.remove_co_owner(
                owner_id, ids["remove_co_owner"]
            )

            user = await get_user(ids["remove_co_owner"])
            assert user.role == "USER"
            assert user.role_id == role_ids["USER"]
            assert await permission_count(co_owner_user_id) == 0

            print("TEST 10: Co-owner bekor qilindi, ruxsatlar o'chdi: OK")

            # TEST 11: Owner bo'lmagan shaxs Co-owner tayinlay olmaydi.
            denied = False
            try:
                await co_owner_service.set_co_owner(
                    ids["unauthorized"],
                    910000000111,
                    "Unauthorized",
                )
            except PermissionError:
                denied = True

            assert denied
            print("TEST 11: Ruxsatsiz Co-owner tayinlash bloklandi: OK")

            # TEST 12: Audit yozuvlari tekshiriladi.
            async with TestSession() as session:
                admin_logs = await session.scalar(
                    select(func.count()).select_from(AuditLog).where(
                        AuditLog.action.in_(
                            ["ADD_ADMIN", "REMOVE_ADMIN"]
                        )
                    )
                )

                co_owner_logs = await session.scalar(
                    select(func.count()).select_from(AuditLog).where(
                        AuditLog.action.in_(
                            ["SET_CO_OWNER", "REMOVE_CO_OWNER"]
                        )
                    )
                )

                assert admin_logs == 2
                assert co_owner_logs == 2

            print("TEST 12: Audit jurnali tekshirildi: OK")

            print("\nBARCHA 12 TA TEST MUVAFFAQIYATLI!")

        finally:
            await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
