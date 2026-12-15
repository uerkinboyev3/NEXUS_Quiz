
from sqlalchemy import select, func

from app.core.settings import OWNER_TELEGRAM_ID
from app.models.user import User
from app.models.approval import ApprovalRequest
from app.models.audit_log import AuditLog


def require_owner(telegram_id: int):
    if telegram_id != OWNER_TELEGRAM_ID:
        raise PermissionError(
            "Bu bo'lim faqat Primary Owner uchun!"
        )


async def get_dashboard_stats(session, actor_telegram_id: int):
    require_owner(actor_telegram_id)

    users_result = await session.execute(
        select(func.count(User.id))
    )

    pending_result = await session.execute(
        select(func.count(ApprovalRequest.id)).where(
            ApprovalRequest.status == "PENDING"
        )
    )

    return {
        "total_users": users_result.scalar_one(),
        "pending_requests": pending_result.scalar_one(),
    }


async def get_recent_audit_logs(
    session,
    actor_telegram_id: int,
    limit: int = 20,
):
    require_owner(actor_telegram_id)

    if not 1 <= limit <= 100:
        raise ValueError("Limit 1 dan 100 gacha bo'lishi kerak!")

    result = await session.execute(
        select(AuditLog)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )

    return result.scalars().all()

