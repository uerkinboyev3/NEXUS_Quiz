
import asyncio
import tempfile
from pathlib import Path

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import (
    create_async_engine,
    async_sessionmaker,
    AsyncSession,
)
from sqlalchemy.exc import IntegrityError

import app.models

from app.database.database import Base
from app.models.user import User
from app.models.role import Role
from app.models.permission import Permission, RolePermission
from app.models.user_permission import UserPermission
from app.models.approval import ApprovalRequest

import app.services.admin_management_service as admin_service
import app.services.co_owner_service as co_service

from app.permissions.permission_service import (
    check_permission,
    PermissionDenied,
    ApprovalRequired,
)


async def main():
    owner_id = admin_service.OWNER_TELEGRAM_ID

    test_ids = {
        "admin": 900000000001,
        "co_owner": 900000000002,
        "ordinary": 900000000003,
        "pending": 900000000004,
    }

    with tempfile.TemporaryDirectory(prefix="nexus_test_") as temp:
        db_path = Path(temp) / "nexus_test.db"

        engine = create_async_engine(
            f"sqlite+aiosqlite:///{db_path.as_posix()}",
            echo=False,
        )

        TestSession = async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

        admin_service.AsyncSessionLocal = TestSession
        co_service.AsyncSessionLocal = TestSession

        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            # Test rollari va ruxsatlarini yaratish.
            async with TestSession() as session:
                roles = {
                    name: Role(
                        name=name,
                        description="Test role",
                        is_system=True,
                    )
                    for name in (
                        "PRIMARY_OWNER",
                        "ADMIN",
                        "CO_OWNER",
                        "USER",
                    )
                }

                permissions = {
                    code: Permission(
                        code=code,
                        description="Test permission",
                    )
                    for code in ("VIEW_USERS", "BAN_USER")
                }

                session.add_all(list(roles.values()))
                session.add_all(list(permissions.values()))
                await session.commit()

                role_ids = {
                    name: role.id for name, role in roles.items()
                }

                permission_ids = {
                    code: permission.id
                    for code, permission in permissions.items()
                }

            # TEST 1: Admin vakolati va ruxsatlarini bekor qilish.
            await admin_service.add_admin(
                owner_id,
                test_ids["admin"],
                "Test Admin",
            )

            async with TestSession() as session:
                user = await session.scalar(
                    select(User).where(
                        User.telegram_id == test_ids["admin"]
                    )
                )

                session.add(
                    UserPermission(
                        user_id=user.id,
                        permission_id=permission_ids["VIEW_USERS"],
                        mode="ON",
                    )
                )
                await session.commit()

                user = await session.scalar(
                    select(User).where(
                        User.telegram_id == test_ids["admin"]
                    )
                )

                assert await check_permission(
                    session, user, "VIEW_USERS"
                ) is True

            await admin_service.remove_admin(
                owner_id,
                test_ids["admin"],
            )

            async with TestSession() as session:
                user = await session.scalar(
                    select(User).where(
                        User.telegram_id == test_ids["admin"]
                    )
                )

                remaining = await session.scalar(
                    select(func.count()).select_from(
                        UserPermission
                    ).where(
                        UserPermission.user_id == user.id
                    )
                )

                assert user.role == "USER"
                assert remaining == 0

            print(
                "TEST 1: Admin vakolati va ruxsatlari bekor qilindi: OK"
            )

            # TEST 2: Co-owner individual ruxsatlarini tozalash.
            await co_service.set_co_owner(
                owner_id,
                test_ids["co_owner"],
                "Test Co-owner",
            )

            async with TestSession() as session:
                user = await session.scalar(
                    select(User).where(
                        User.telegram_id == test_ids["co_owner"]
                    )
                )

                session.add(
                    UserPermission(
                        user_id=user.id,
                        permission_id=permission_ids["VIEW_USERS"],
                        mode="ON",
                    )
                )
                await session.commit()

            await co_service.remove_co_owner(
                owner_id,
                test_ids["co_owner"],
            )

            async with TestSession() as session:
                user = await session.scalar(
                    select(User).where(
                        User.telegram_id == test_ids["co_owner"]
                    )
                )

                remaining = await session.scalar(
                    select(func.count()).select_from(
                        UserPermission
                    ).where(
                        UserPermission.user_id == user.id
                    )
                )

                assert user.role == "USER"
                assert remaining == 0

            print(
                "TEST 2: Co-owner vakolati va ruxsatlari bekor qilindi: OK"
            )

            # TEST 3: Oddiy USER individual ON bilan ham vakolat ololmaydi.
            async with TestSession() as session:
                user = User(
                    telegram_id=test_ids["ordinary"],
                    full_name="Ordinary Test User",
                    role="USER",
                    role_id=role_ids["USER"],
                    is_active=True,
                )

                session.add(user)
                await session.flush()

                session.add(
                    UserPermission(
                        user_id=user.id,
                        permission_id=permission_ids["VIEW_USERS"],
                        mode="ON",
                    )
                )
                await session.commit()

                user = await session.scalar(
                    select(User).where(
                        User.telegram_id == test_ids["ordinary"]
                    )
                )

                denied = False

                try:
                    await check_permission(
                        session,
                        user,
                        "VIEW_USERS",
                    )
                except PermissionDenied:
                    denied = True

                assert denied, (
                    "USER uchun ruxsat noto'g'ri berildi!"
                )

            print(
                "TEST 3: USER individual ruxsat bilan ham bloklandi: OK"
            )

            # TEST 4: Takroriy PENDING so'rovlar bloklanadi.
            async with TestSession() as session:
                user = User(
                    telegram_id=test_ids["pending"],
                    full_name="Pending Test User",
                    role="CO_OWNER",
                    role_id=role_ids["CO_OWNER"],
                    is_active=True,
                )

                session.add(user)

                session.add(
                    RolePermission(
                        role_id=role_ids["CO_OWNER"],
                        permission_id=permission_ids["BAN_USER"],
                        mode="APPROVAL_REQUIRED",
                    )
                )

                session.add(
                    ApprovalRequest(
                        requester_telegram_id=test_ids["pending"],
                        role_id=role_ids["CO_OWNER"],
                        permission_code="BAN_USER",
                        details="Test request 1",
                        status="PENDING",
                    )
                )

                await session.commit()

            # Ikkinchi aynan bir xil so'rov rad etilishi kerak.
            duplicate_blocked = False

            async with TestSession() as session:
                session.add(
                    ApprovalRequest(
                        requester_telegram_id=test_ids["pending"],
                        role_id=role_ids["CO_OWNER"],
                        permission_code="BAN_USER",
                        details="Test request 2",
                        status="PENDING",
                    )
                )

                try:
                    await session.flush()
                except IntegrityError:
                    duplicate_blocked = True
                    await session.rollback()

            assert duplicate_blocked, (
                "Takroriy PENDING so'rov bloklanmadi!"
            )

            # Bitta PENDING so'rov saqlanganini tekshirish.
            async with TestSession() as session:
                pending_count = await session.scalar(
                    select(func.count())
                    .select_from(ApprovalRequest)
                    .where(
                        ApprovalRequest.requester_telegram_id
                        == test_ids["pending"],
                        ApprovalRequest.permission_code == "BAN_USER",
                        ApprovalRequest.status == "PENDING",
                    )
                )

                assert pending_count == 1, (
                    f"PENDING so'rovlar soni noto'g'ri: {pending_count}"
                )

                user = await session.scalar(
                    select(User).where(
                        User.telegram_id == test_ids["pending"]
                    )
                )

                approval_required = False

                try:
                    await check_permission(
                        session,
                        user,
                        "BAN_USER",
                    )
                except ApprovalRequired:
                    approval_required = True

                assert approval_required

            print(
                "TEST 4: Takroriy PENDING so'rov bloklandi: OK"
            )

            print(
                "\nBARCHA 4 TA TEST MUVAFFAQIYATLI!"
            )

        finally:
            await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
