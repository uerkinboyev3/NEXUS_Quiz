from datetime import datetime, timezone

from sqlalchemy import select, update

from app.core.settings import OWNER_TELEGRAM_ID
from app.models.approval import ApprovalRequest
from app.models.permission import Permission, RolePermission
from app.models.role import Role
from app.models.user_permission import UserPermission
from app.models.user import User
from app.audit.audit_service import write_audit_log


async def get_pending_requests(session, actor_telegram_id: int):
    if actor_telegram_id != OWNER_TELEGRAM_ID:
        raise PermissionError(
            "Faqat Primary Owner so'rovlarni ko'ra oladi!"
        )

    result = await session.execute(
        select(ApprovalRequest)
        .where(ApprovalRequest.status == "PENDING")
        .order_by(ApprovalRequest.created_at.asc())
    )

    return result.scalars().all()


async def review_approval_request(
    session,
    actor_telegram_id: int,
    request_id: int,
    decision: str,
):
    # Faqat haqiqiy Primary Owner qaror qabul qiladi.
    if actor_telegram_id != OWNER_TELEGRAM_ID:
        raise PermissionError(
            "Faqat Primary Owner qaror qabul qiladi!"
        )

    if not isinstance(decision, str):
        raise ValueError("Qaror matn ko'rinishida bo'lishi kerak!")

    decision = decision.strip().upper()

    if decision not in {"APPROVED", "REJECTED"}:
        raise ValueError(
            "Qaror APPROVED yoki REJECTED bo'lishi kerak!"
        )

    if (
        isinstance(request_id, bool)
        or not isinstance(request_id, int)
        or request_id <= 0
    ):
        raise ValueError("So'rov ID noto'g'ri!")

    result = await session.execute(
        select(ApprovalRequest).where(
            ApprovalRequest.id == request_id
        )
    )

    request = result.scalar_one_or_none()

    if request is None:
        raise ValueError("So'rov topilmadi!")

    if request.status != "PENDING":
        raise ValueError("Bu so'rov avval ko'rib chiqilgan!")

    user = None
    permission = None

    if decision == "APPROVED":
        if request.role_id is None:
            raise ValueError(
                "So'rovda rol ma'lumoti yo'q. "
                "Xavfsizlik uchun tasdiqlash mumkin emas."
            )

        if not isinstance(request.permission_code, str):
            raise ValueError("So'rovdagi ruxsat kodi noto'g'ri!")

        permission_code = request.permission_code.strip().upper()

        if not permission_code:
            raise ValueError("So'rovdagi ruxsat kodi bo'sh!")

        user_result = await session.execute(
            select(User).where(
                User.telegram_id == request.requester_telegram_id
            )
        )
        user = user_result.scalar_one_or_none()

        if user is None or not user.is_active:
            raise ValueError(
                "Foydalanuvchi mavjud emas yoki faol emas!"
            )

        if user.role not in {"ADMIN", "CO_OWNER"}:
            raise ValueError(
                "So'rov yuboruvchining boshqaruv roli mavjud emas!"
            )

        if user.role_id != request.role_id:
            raise ValueError(
                "Foydalanuvchining roli so'rov yuborilgandan beri o'zgargan!"
            )

        role_result = await session.execute(
            select(Role).where(Role.id == user.role_id)
        )
        actual_role = role_result.scalar_one_or_none()

        if (
            actual_role is None
            or actual_role.name != user.role
            or actual_role.name not in {"ADMIN", "CO_OWNER"}
        ):
            raise ValueError(
                "Foydalanuvchining role va role_id qiymatlari mos emas!"
            )

        permission_result = await session.execute(
            select(Permission).where(
                Permission.code == permission_code
            )
        )
        permission = permission_result.scalar_one_or_none()

        if permission is None:
            raise ValueError("Ruxsat kodi bazada topilmadi!")

        # Owner tasdig'i hozir ham talab qilinayotganini tekshirish.
        role_permission_result = await session.execute(
            select(RolePermission.mode).where(
                RolePermission.role_id == actual_role.id,
                RolePermission.permission_id == permission.id,
            )
        )
        role_mode = role_permission_result.scalar_one_or_none()

        if role_mode != "APPROVAL_REQUIRED":
            raise ValueError(
                "Bu ruxsat endi Owner tasdig'ini talab qilmaydi. "
                "So'rov tasdiqlanmadi."
            )

    reviewed_at = datetime.now(timezone.utc)

    # Holatni faqat PENDING bo'lib turgan paytda o'zgartirish.
    # Bu parallel takroriy tasdiqlashlarning oldini olishga yordam beradi.
    update_result = await session.execute(
        update(ApprovalRequest)
        .where(
            ApprovalRequest.id == request_id,
            ApprovalRequest.status == "PENDING",
        )
        .values(
            status=decision,
            reviewed_by=actor_telegram_id,
            reviewed_at=reviewed_at,
        )
        .execution_options(synchronize_session=False)
    )

    if update_result.rowcount != 1:
        raise ValueError(
            "So'rov boshqa jarayonda ko'rib chiqilgan. "
            "Sahifani yangilab qayta tekshiring."
        )

    if decision == "APPROVED":
        individual_result = await session.execute(
            select(UserPermission).where(
                UserPermission.user_id == user.id,
                UserPermission.permission_id == permission.id,
            )
        )
        individual = individual_result.scalar_one_or_none()

        if individual is None:
            session.add(
                UserPermission(
                    user_id=user.id,
                    permission_id=permission.id,
                    mode="ON",
                )
            )
        else:
            individual.mode = "ON"

    request.status = decision
    request.reviewed_by = actor_telegram_id
    request.reviewed_at = reviewed_at

    await write_audit_log(
        session,
        actor_telegram_id=actor_telegram_id,
        action=f"APPROVAL_REQUEST_{decision}",
        target_telegram_id=request.requester_telegram_id,
        details=(
            f"Request ID={request.id}; "
            f"Permission={request.permission_code}; "
            f"Role ID={request.role_id}; "
            f"Individual={decision == 'APPROVED'}; "
            f"Applied={decision == 'APPROVED'}"
        ),
    )

    await session.commit()

    return request
