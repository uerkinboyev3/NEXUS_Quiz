
from sqlalchemy import select, func

from app.core.settings import OWNER_TELEGRAM_ID
from app.models.user import User
from app.permissions.permission_service import check_permission
from app.audit.audit_service import write_audit_log


async def get_users(session, actor_telegram_id: int, limit: int = 50):
    actor_result = await session.execute(
        select(User).where(User.telegram_id == actor_telegram_id)
    )
    actor = actor_result.scalar_one_or_none()

    if not actor or not actor.is_active:
        raise PermissionError("Faol hisob talab qilinadi!")

    await check_permission(session, actor, "VIEW_USERS")

    limit = max(1, min(limit, 100))

    result = await session.execute(
        select(User).order_by(User.created_at.desc()).limit(limit)
    )

    return result.scalars().all()


async def search_user(session, actor_telegram_id: int, target_telegram_id: int):
    actor_result = await session.execute(
        select(User).where(User.telegram_id == actor_telegram_id)
    )
    actor = actor_result.scalar_one_or_none()

    if not actor or not actor.is_active:
        raise PermissionError("Faol hisob talab qilinadi!")

    await check_permission(session, actor, "VIEW_USERS")

    result = await session.execute(
        select(User).where(User.telegram_id == target_telegram_id)
    )

    return result.scalar_one_or_none()


async def set_user_active(
    session,
    actor_telegram_id: int,
    target_telegram_id: int,
    active: bool,
):
    if not isinstance(active, bool):
        raise ValueError("active True yoki False bo'lishi kerak!")

    actor_result = await session.execute(
        select(User).where(User.telegram_id == actor_telegram_id)
    )
    actor = actor_result.scalar_one_or_none()

    if not actor or not actor.is_active:
        raise PermissionError("Faol hisob talab qilinadi!")

    target_result = await session.execute(
        select(User).where(User.telegram_id == target_telegram_id)
    )
    target = target_result.scalar_one_or_none()

    if not target:
        raise ValueError("Foydalanuvchi topilmadi!")

    if target.telegram_id == OWNER_TELEGRAM_ID:
        raise PermissionError("Owner hisobini o'zgartirib bo'lmaydi!")

    if target.role in ("CO_OWNER", "PRIMARY_OWNER"):
        raise PermissionError("Ushbu rolni bu xizmat orqali o'zgartirib bo'lmaydi!")

    permission_code = "UNBAN_USER" if active else "BAN_USER"

    await check_permission(session, actor, permission_code)

    target.is_active = active

    await write_audit_log(
        session,
        actor_telegram_id=actor_telegram_id,
        action="ACTIVATE_USER" if active else "DEACTIVATE_USER",
        target_telegram_id=target_telegram_id,
        details="Foydalanuvchi holati o'zgartirildi",
    )

    await session.flush()
    return True


async def get_user_count(session, actor_telegram_id: int):
    actor_result = await session.execute(
        select(User).where(User.telegram_id == actor_telegram_id)
    )
    actor = actor_result.scalar_one_or_none()

    if not actor or not actor.is_active:
        raise PermissionError("Faol hisob talab qilinadi!")

    await check_permission(session, actor, "VIEW_USERS")

    return await session.scalar(
        select(func.count()).select_from(User)
    )
