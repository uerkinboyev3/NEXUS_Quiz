from app.models.approval import ApprovalRequest


async def create_approval_request(
    session,
    requester_telegram_id: int,
    permission_code: str,
    role_id: int,
    details: str = None,
):
    request = ApprovalRequest(
        requester_telegram_id=requester_telegram_id,
        role_id=role_id,
        permission_code=permission_code,
        details=details,
        status="PENDING",
    )

    session.add(request)
    await session.flush()
    return request
