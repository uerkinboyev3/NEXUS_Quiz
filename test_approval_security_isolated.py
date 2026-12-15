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
from app.models.permission import Permission, RolePermission
from app.models.user_permission import UserPermission
from app.models.approval import ApprovalRequest
from app.models.audit_log import AuditLog

from app.services.approval_review_service import (
    review_approval_request,
)


async def main():
    owner_id = OWNER_TELEGRAM_ID

    test_ids = {
        "admin": 910000000001,
        "inactive": 910000000002,
        "wrong_role": 910000000003,
        "rejected": 910000000004,
        "other_actor": 910000000005,
    }

    with tempfile.TemporaryDirectory(prefix="nexus_approval_test_") as temp:
        db_path = Path(temp) / "approval_test.db"

        engine = create_async_engine(
            f"sqlite+aiosqlite:///{db_path.as_posix()}",
            echo=False,
        )

        TestSession = async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            # 1. Test rollari va ruxsatini yaratish.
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

                permission = Permission(
                    code="BAN_USER",
                    description="Test permission",
                )

                session.add_all(list(roles.values()))
                session.add(permission)
                await session.commit()

                role_ids = {
                    name: role.id for name, role in roles.items()
                }
                permission_id = permission.id

                session.add(
                    RolePermission(
                        role_id=role_ids["ADMIN"],
                        permission_id=permission_id,
                        mode="APPROVAL_REQUIRED",
                    )
                )
                await session.commit()

            async def create_user(session, telegram_id, role, active=True):
                user = User(
                    telegram_id=telegram_id,
                    full_name="Test User",
                    role=role,
                    role_id=role_ids[role],
                    is_active=active,
                )
                session.add(user)
                await session.flush()
                return user

            async def create_request(session, telegram_id, role_id):
                request = ApprovalRequest(
                    requester_telegram_id=telegram_id,
                    role_id=role_id,
                    permission_code="BAN_USER",
                    details="Isolated security test",
                    status="PENDING",
                )
                session.add(request)
                await session.flush()
                return request.id

            # TEST 1: To'g'ri ADMIN so'rovi tasdiqlanadi.
            async with TestSession() as session:
                await create_user(
                    session, test_ids["admin"], "ADMIN"
                )
                request_id = await create_request(
                    session, test_ids["admin"], role_ids["ADMIN"]
                )
                await session.commit()

                request = await review_approval_request(
                    session, owner_id, request_id, "APPROVED"
                )

                assert request.status == "APPROVED"

                user = await session.scalar(
                    select(User).where(
                        User.telegram_id == test_ids["admin"]
                    )
                )

                individual = await session.scalar(
                    select(UserPermission).where(
                        UserPermission.user_id == user.id,
                        UserPermission.permission_id == permission_id,
                    )
                )

                assert individual is not None
                assert individual.mode == "ON"

            print("TEST 1: To'g'ri ADMIN so'rovi tasdiqlandi: OK")

            # TEST 2: Role ID mos kelmasa, tasdiqlash rad etiladi.
            async with TestSession() as session:
                await create_user(
                    session, test_ids["wrong_role"], "ADMIN"
                )
                request_id = await create_request(
                    session,
                    test_ids["wrong_role"],
                    role_ids["CO_OWNER"],
                )
                await session.commit()

                denied = False
                try:
                    await review_approval_request(
                        session, owner_id, request_id, "APPROVED"
                    )
                except ValueError:
                    denied = True

                assert denied

                request = await session.get(
                    ApprovalRequest, request_id
                )
                assert request.status == "PENDING"

            print("TEST 2: Noto'g'ri role_id rad etildi: OK")

            # TEST 3: Faol bo'lmagan foydalanuvchi tasdiqlanmaydi.
            async with TestSession() as session:
                await create_user(
                    session,
                    test_ids["inactive"],
                    "ADMIN",
                    active=False,
                )
                request_id = await create_request(
                    session,
                    test_ids["inactive"],
                    role_ids["ADMIN"],
                )
                await session.commit()

                denied = False
                try:
                    await review_approval_request(
                        session, owner_id, request_id, "APPROVED"
                    )
                except ValueError:
                    denied = True

                assert denied

            print("TEST 3: Faol bo'lmagan user rad etildi: OK")

            # TEST 4: Role permission OFF bo'lsa, tasdiqlash rad etiladi.
            async with TestSession() as session:
                role_permission = await session.scalar(
                    select(RolePermission).where(
                        RolePermission.role_id == role_ids["ADMIN"],
                        RolePermission.permission_id == permission_id,
                    )
                )
                role_permission.mode = "OFF"

                user_id = test_ids["other_actor"]
                await create_user(session, user_id, "ADMIN")
                request_id = await create_request(
                    session, user_id, role_ids["ADMIN"]
                )
                await session.commit()

                denied = False
                try:
                    await review_approval_request(
                        session, owner_id, request_id, "APPROVED"
                    )
                except ValueError:
                    denied = True

                assert denied

                request = await session.get(
                    ApprovalRequest, request_id
                )
                assert request.status == "PENDING"

                role_permission.mode = "APPROVAL_REQUIRED"
                await session.commit()

            print("TEST 4: OFF holatidagi ruxsat rad etildi: OK")

            # TEST 5: Bir so'rovni ikkinchi marta tasdiqlash mumkin emas.
            async with TestSession() as session:
                request_id = await create_request(
                    session,
                    test_ids["admin"],
                    role_ids["ADMIN"],
                )
                await session.commit()

                await review_approval_request(
                    session, owner_id, request_id, "APPROVED"
                )

                denied = False
                try:
                    await review_approval_request(
                        session, owner_id, request_id, "APPROVED"
                    )
                except ValueError:
                    denied = True

                assert denied

            print("TEST 5: Takroriy tasdiqlash bloklandi: OK")

            # TEST 6: REJECTED ruxsat bermasligi kerak.
            async with TestSession() as session:
                await create_user(
                    session, test_ids["rejected"], "ADMIN"
                )
                request_id = await create_request(
                    session,
                    test_ids["rejected"],
                    role_ids["ADMIN"],
                )
                await session.commit()

                request = await review_approval_request(
                    session, owner_id, request_id, "REJECTED"
                )

                assert request.status == "REJECTED"

                user = await session.scalar(
                    select(User).where(
                        User.telegram_id == test_ids["rejected"]
                    )
                )

                count = await session.scalar(
                    select(func.count()).select_from(UserPermission).where(
                        UserPermission.user_id == user.id,
                        UserPermission.permission_id == permission_id,
                    )
                )

                assert count == 0

            print("TEST 6: REJECTED ruxsat bermadi: OK")

            # TEST 7: Owner bo'lmagan shaxs qaror qabul qila olmaydi.
            async with TestSession() as session:
                request_id = await create_request(
                    session,
                    test_ids["admin"],
                    role_ids["ADMIN"],
                )
                await session.commit()

                denied = False
                try:
                    await review_approval_request(
                        session,
                        test_ids["other_actor"],
                        request_id,
                        "APPROVED",
                    )
                except PermissionError:
                    denied = True

                assert denied

            print("TEST 7: Owner bo'lmagan shaxs bloklandi: OK")

            # TEST 8: Audit jurnali tekshiriladi.
            async with TestSession() as session:
                audit_count = await session.scalar(
                    select(func.count()).select_from(AuditLog).where(
                        AuditLog.actor_telegram_id == owner_id
                    )
                )

                assert audit_count >= 3

                approved_count = await session.scalar(
                    select(func.count()).select_from(AuditLog).where(
                        AuditLog.action == "APPROVAL_REQUEST_APPROVED"
                    )
                )

                rejected_count = await session.scalar(
                    select(func.count()).select_from(AuditLog).where(
                        AuditLog.action == "APPROVAL_REQUEST_REJECTED"
                    )
                )

                assert approved_count >= 2
                assert rejected_count >= 1

            print("TEST 8: Audit jurnali yozuvlari saqlandi: OK")

            print("\nBARCHA 8 TA TEST MUVAFFAQIYATLI!")

        finally:
            await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
