from sqlalchemy import select

from app.core.settings import OWNER_TELEGRAM_ID
from app.models.permission import Permission, RolePermission
from app.models.role import Role
from app.models.user_permission import UserPermission
from app.models.approval import ApprovalRequest


class PermissionDenied(Exception):
    pass


class ApprovalRequired(Exception):
    pass


async def check_permission(session, user, permission_code: str):
    # Foydalanuvchi mavjudligini tekshirish.
    if user is None:
        raise PermissionDenied("Foydalanuvchi topilmadi!")

    # Primary Owner faqat Telegram ID orqali aniqlanadi.
    if user.telegram_id == OWNER_TELEGRAM_ID:
        return True

    if not user.is_active:
        raise PermissionDenied("Hisob faol emas!")

    # Owner rolini boshqa foydalanuvchi egallay olmaydi.
    if user.role == "PRIMARY_OWNER":
        raise PermissionDenied("Primary Owner ID himoyasi!")

    # Ruxsat kodi formatini tekshirish.
    if not isinstance(permission_code, str):
        raise ValueError("Permission kodi matn bo'lishi kerak!")

    permission_code = permission_code.strip().upper()

    if not permission_code:
        raise ValueError("Permission kodi bo'sh bo'lmasligi kerak!")

    # Faqat boshqaruv rollari davom eta oladi.
    if user.role not in {"ADMIN", "CO_OWNER"}:
        raise PermissionDenied(
            "Bu rol uchun boshqaruv vakolati mavjud emas!"
        )

    # Role nomi va role_id bazada bir-biriga mosligini tekshirish.
    if user.role_id is None:
        raise PermissionDenied("Foydalanuvchining roli belgilanmagan!")

    role_result = await session.execute(
        select(Role).where(Role.id == user.role_id)
    )
    actual_role = role_result.scalar_one_or_none()

    if actual_role is None or actual_role.name != user.role:
        raise PermissionDenied(
            "Foydalanuvchi roli va role_id mos emas!"
        )

    if actual_role.name not in {"ADMIN", "CO_OWNER"}:
        raise PermissionDenied(
            "Bu rol uchun boshqaruv vakolati mavjud emas!"
        )

    # 1. Avval individual ruxsatni tekshirish.
    individual_result = await session.execute(
        select(UserPermission)
        .join(
            Permission,
            Permission.id == UserPermission.permission_id,
        )
        .where(
            UserPermission.user_id == user.id,
            Permission.code == permission_code,
        )
    )

    individual = individual_result.scalar_one_or_none()

    if individual is not None:
        if individual.mode == "ON":
            return True

        if individual.mode == "OFF":
            raise PermissionDenied(
                "Bu foydalanuvchiga individual ruxsat berilmagan!"
            )

        raise PermissionDenied(
            "Individual ruxsat holati noto'g'ri!"
        )

    # 2. Individual sozlama bo'lmasa, rol ruxsatini tekshirish.
    role_permission_result = await session.execute(
        select(RolePermission.mode)
        .join(
            Permission,
            Permission.id == RolePermission.permission_id,
        )
        .where(
            RolePermission.role_id == actual_role.id,
            Permission.code == permission_code,
        )
    )

    role_mode = role_permission_result.scalar_one_or_none()

    if role_mode == "ON":
        return True

    if role_mode == "APPROVAL_REQUIRED":
        # Bir xil ruxsat uchun takroriy PENDING so'rov yaratmaymiz.
        pending_result = await session.execute(
            select(ApprovalRequest).where(
                ApprovalRequest.requester_telegram_id == user.telegram_id,
                ApprovalRequest.permission_code == permission_code,
                ApprovalRequest.status == "PENDING",
            ).limit(1)
        )

        pending = pending_result.scalars().first()

        if pending is None:
            request = ApprovalRequest(
                requester_telegram_id=user.telegram_id,
                role_id=actual_role.id,
                permission_code=permission_code,
                details="Owner tasdig'i talab qilinadi",
                status="PENDING",
            )
            session.add(request)
            await session.commit()

        raise ApprovalRequired(
            "Ushbu ruxsat uchun Owner tasdig'i talab qilinadi!"
        )

    raise PermissionDenied(
        "Ushbu amal uchun ruxsat mavjud emas!"
    )
