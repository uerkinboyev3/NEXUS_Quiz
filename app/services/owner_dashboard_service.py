
from sqlalchemy import select, func
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.settings import OWNER_TELEGRAM_ID
from app.models.user import User
from app.models.approval import ApprovalRequest
from app.models.audit_log import AuditLog
from app.models.ai_usage import AIUsageLog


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




async def get_ai_usage_stats(session, actor_telegram_id: int):
    require_owner(actor_telegram_id)

    totals = await session.execute(
        select(
            func.count(AIUsageLog.id),
            func.coalesce(func.sum(AIUsageLog.prompt_token_count), 0),
            func.coalesce(func.sum(AIUsageLog.candidates_token_count), 0),
            func.coalesce(func.sum(AIUsageLog.thoughts_token_count), 0),
            func.coalesce(func.sum(AIUsageLog.total_token_count), 0),
        )
    )

    row = totals.one()

    models_result = await session.execute(
        select(
            AIUsageLog.model,
            func.count(AIUsageLog.id),
            func.coalesce(func.sum(AIUsageLog.total_token_count), 0),
        )
        .group_by(AIUsageLog.model)
        .order_by(func.sum(AIUsageLog.total_token_count).desc())
    )

    kinds_result = await session.execute(
        select(
            AIUsageLog.usage_kind,
            func.count(AIUsageLog.id),
        )
        .group_by(AIUsageLog.usage_kind)
    )

    return {
        "total_requests": row[0],
        "prompt_tokens": row[1],
        "candidate_tokens": row[2],
        "thoughts_tokens": row[3],
        "total_tokens": row[4],
        "models": models_result.all(),
        "kinds": dict(kinds_result.all()),
    }



async def get_ai_usage_period_stats(session, actor_telegram_id: int):
    require_owner(actor_telegram_id)

    now = datetime.now(ZoneInfo("Asia/Tashkent"))
    today = now.date()
    daily_start = today - timedelta(days=6)

    month_index = today.year * 12 + today.month - 1 - 5
    start_year, start_month_index = divmod(month_index, 12)
    monthly_start = f"{start_year:04d}-{start_month_index + 1:02d}"

    local_created = func.datetime(
        AIUsageLog.created_at, "+5 hours"
    )
    day_expr = func.date(local_created)
    month_expr = func.strftime("%Y-%m", local_created)

    daily_result = await session.execute(
        select(
            day_expr,
            func.count(AIUsageLog.id),
            func.coalesce(func.sum(AIUsageLog.total_token_count), 0),
        )
        .where(
            day_expr >= daily_start.isoformat(),
            day_expr <= today.isoformat(),
        )
        .group_by(day_expr)
        .order_by(day_expr)
    )

    monthly_result = await session.execute(
        select(
            month_expr,
            func.count(AIUsageLog.id),
            func.coalesce(func.sum(AIUsageLog.total_token_count), 0),
        )
        .where(month_expr >= monthly_start)
        .group_by(month_expr)
        .order_by(month_expr)
    )

    return {
        "daily": daily_result.all(),
        "monthly": monthly_result.all(),
    }
