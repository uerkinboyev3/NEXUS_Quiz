from app.models.audit_log import AuditLog


async def write_audit_log(
    session,
    actor_telegram_id: int,
    action: str,
    target_telegram_id: int = None,
    details: str = None,
):
    log = AuditLog(
        actor_telegram_id=actor_telegram_id,
        action=action,
        target_telegram_id=target_telegram_id,
        details=details,
    )

    session.add(log)
    await session.flush()

    return log