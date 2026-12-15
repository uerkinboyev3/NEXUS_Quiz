
from sqlalchemy import select

from app.core.settings import OWNER_TELEGRAM_ID
from app.database.database import AsyncSessionLocal
from app.models.role import Role
from app.models.permission import Permission, RolePermission
from app.audit.audit_service import write_audit_log


ALLOWED_MODES = {
    "ON",
    "APPROVAL_REQUIRED",
    "OFF",
}

PROTECTED_ROLES = {
    "PRIMARY_OWNER",
}


async def set_permission_mode(
    actor_telegram_id: int,
    role_name: str,
    permission_code: str,
    mode: str,
):
    # Faqat Primary Owner ruxsatlarni o'zgartiradi.
    if actor_telegram_id != OWNER_TELEGRAM_ID:
        raise PermissionError(
            "Bu amal faqat Primary Owner uchun!"
        )

    role_name = role_name.upper()
    permission_code = permission_code.upper()
    mode = mode.upper()

    if role_name in PROTECTED_ROLES:
        raise PermissionError(
            "Primary Owner rolini o'zgartirib bo'lmaydi!"
        )

    if role_name not in {"CO_OWNER", "ADMIN"}:
        raise ValueError("Noto'g'ri rol nomi!")

    if mode not in ALLOWED_MODES:
        raise ValueError("Noto'g'ri ruxsat rejimi!")

    async with AsyncSessionLocal() as session:
        role_result = await session.execute(
            select(Role).where(Role.name == role_name)
        )
        role = role_result.scalar_one_or_none()

        if not role:
            raise ValueError("Rol topilmadi!")

        permission_result = await session.execute(
            select(Permission).where(
                Permission.code == permission_code
            )
        )
        permission = permission_result.scalar_one_or_none()

        if not permission:
            raise ValueError("Ruxsat kodi topilmadi!")

        result = await session.execute(
            select(RolePermission).where(
                RolePermission.role_id == role.id,
                RolePermission.permission_id == permission.id,
            )
        )
        role_permission = result.scalar_one_or_none()

        if not role_permission:
            role_permission = RolePermission(
                role_id=role.id,
                permission_id=permission.id,
                mode=mode,
            )
            session.add(role_permission)
        else:
            role_permission.mode = mode

        await write_audit_log(
            session,
            actor_telegram_id=actor_telegram_id,
            action="CHANGE_PERMISSION_MODE",
            details=(
                f"Role={role_name}; "
                f"Permission={permission_code}; "
                f"Mode={mode}"
            ),
        )

        await session.commit()

        return True
