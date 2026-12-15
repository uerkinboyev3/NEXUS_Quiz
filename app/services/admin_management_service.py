from sqlalchemy import select, delete

from app.core.settings import OWNER_TELEGRAM_ID
from app.database.database import AsyncSessionLocal
from app.models.user import User
from app.models.role import Role
from app.models.user_permission import UserPermission
from app.audit.audit_service import write_audit_log


async def add_admin(
    actor_telegram_id: int,
    target_telegram_id: int,
    full_name: str,
):
    if actor_telegram_id != OWNER_TELEGRAM_ID:
        raise PermissionError(
            "Faqat Primary Owner Admin tayinlay oladi!"
        )

    if (
        not isinstance(target_telegram_id, int)
        or isinstance(target_telegram_id, bool)
        or target_telegram_id <= 0
        or not isinstance(full_name, str)
        or not full_name.strip()
    ):
        raise ValueError("Telegram ID yoki ism noto'g'ri!")

    if target_telegram_id == OWNER_TELEGRAM_ID:
        raise ValueError("Owner'ni Admin qilib bo'lmaydi!")

    async with AsyncSessionLocal() as session:
        role_result = await session.execute(
            select(Role).where(Role.name == "ADMIN")
        )
        admin_role = role_result.scalar_one_or_none()

        if not admin_role:
            raise ValueError("ADMIN roli topilmadi!")

        result = await session.execute(
            select(User).where(User.telegram_id == target_telegram_id)
        )
        user = result.scalar_one_or_none()

        if user:
            if user.role not in {"USER", "ADMIN"}:
                raise PermissionError(
                    "Bu foydalanuvchining rolini Admin bilan "
                    "almashtirib bo'lmaydi!"
                )

            if not user.is_active:
                raise PermissionError(
                    "Faol bo'lmagan hisobga Admin vakolati berilmaydi!"
                )

            if user.role_id is not None:
                current_role = await session.get(Role, user.role_id)

                if not current_role or current_role.name != user.role:
                    raise PermissionError(
                        "Foydalanuvchining role va role_id qiymatlari "
                        "mos emas. Avval bazadagi rolni tekshiring!"
                    )
            elif user.role != "USER":
                raise PermissionError(
                    "Admin rolining role_id qiymati mavjud emas!"
                )

            user.full_name = full_name.strip()
            user.role = "ADMIN"
            user.role_id = admin_role.id

        else:
            user = User(
                telegram_id=target_telegram_id,
                full_name=full_name.strip(),
                role="ADMIN",
                role_id=admin_role.id,
                is_active=True,
            )
            session.add(user)

        await write_audit_log(
            session,
            actor_telegram_id=actor_telegram_id,
            action="ADD_ADMIN",
            target_telegram_id=target_telegram_id,
            details="Primary Owner Admin tayinladi",
        )

        await session.commit()
        return True


async def remove_admin(
    actor_telegram_id: int,
    target_telegram_id: int,
):
    if actor_telegram_id != OWNER_TELEGRAM_ID:
        raise PermissionError(
            "Faqat Primary Owner Admin vakolatini bekor qilishi mumkin!"
        )

    if (
        not isinstance(target_telegram_id, int)
        or isinstance(target_telegram_id, bool)
        or target_telegram_id <= 0
    ):
        raise ValueError("Telegram ID noto'g'ri!")

    if target_telegram_id == OWNER_TELEGRAM_ID:
        raise PermissionError("Owner hisobiga tegib bo'lmaydi!")

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(User).where(User.telegram_id == target_telegram_id)
        )
        user = result.scalar_one_or_none()

        if not user or user.role != "ADMIN":
            raise ValueError("Admin topilmadi!")

        admin_role_result = await session.execute(
            select(Role).where(Role.name == "ADMIN")
        )
        admin_role = admin_role_result.scalar_one_or_none()

        if not admin_role or user.role_id != admin_role.id:
            raise PermissionError(
                "Admin role va role_id qiymatlari mos emas!"
            )

        user_role_result = await session.execute(
            select(Role).where(Role.name == "USER")
        )
        user_role = user_role_result.scalar_one_or_none()

        if not user_role:
            raise ValueError("USER roli topilmadi!")

        revoked_result = await session.execute(
            delete(UserPermission).where(
                UserPermission.user_id == user.id
            )
        )
        revoked_count = revoked_result.rowcount or 0

        user.role = "USER"
        user.role_id = user_role.id

        await write_audit_log(
            session,
            actor_telegram_id=actor_telegram_id,
            action="REMOVE_ADMIN",
            target_telegram_id=target_telegram_id,
            details=(
                "Primary Owner Admin vakolatini bekor qildi; "
                f"individual ruxsatlar bekor qilindi: {revoked_count}"
            ),
        )

        await session.commit()
        return True
