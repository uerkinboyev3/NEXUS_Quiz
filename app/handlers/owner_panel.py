
import logging

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import (
    Message,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    CallbackQuery,
)

from sqlalchemy import select

from app.core.settings import OWNER_TELEGRAM_ID
from app.database.database import AsyncSessionLocal
from app.models.user import User

from app.services.owner_dashboard_service import (
    get_dashboard_stats,
    get_recent_audit_logs,
)

from app.services.approval_review_service import (
    get_pending_requests,
    review_approval_request,
)

from app.services.admin_management_service import (
    add_admin,
    remove_admin,
)

from app.services.co_owner_service import (
    set_co_owner,
    remove_co_owner,
)

router = Router()
logger = logging.getLogger(__name__)


def is_owner(user_id: int) -> bool:
    return user_id == OWNER_TELEGRAM_ID


def owner_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="📊 Statistika",
                callback_data="owner_stats"
            )
        ],
        [
            InlineKeyboardButton(
                text="📋 Tasdiqlash markazi",
                callback_data="owner_approvals"
            )
        ],
        [
            InlineKeyboardButton(
                text="👥 Adminlar ro'yxati",
                callback_data="owner_admins"
            )
        ],
        [
            InlineKeyboardButton(
                text="⚙️ Admin boshqaruvi",
                callback_data="owner_admin_help"
            )
        ],
        [
            InlineKeyboardButton(
                text="👑 Co-owner boshqaruvi",
                callback_data="owner_coowner_help"
            )
        ],
        [
            InlineKeyboardButton(
                text="📝 Audit jurnali",
                callback_data="owner_audit"
            )
        ],
        [
            InlineKeyboardButton(
                text="🔄 Yangilash",
                callback_data="owner_home"
            )
        ],
    ])


def approval_keyboard(request_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="✅ Tasdiqlash",
                callback_data=f"owner_review:APPROVED:{request_id}"
            ),
            InlineKeyboardButton(
                text="❌ Rad etish",
                callback_data=f"owner_review:REJECTED:{request_id}"
            ),
        ]
    ])


def owner_help_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="👥 Adminlar ro'yxati",
                callback_data="owner_admins"
            )
        ],
        [
            InlineKeyboardButton(
                text="🏠 Bosh menyu",
                callback_data="owner_home"
            )
        ]
    ])


@router.message(Command("owner"))
async def owner_command(message: Message):
    if not message.from_user or not is_owner(message.from_user.id):
        await message.answer("⛔ Sizda bu panelga kirish huquqi yo'q.")
        return

    await message.answer(
        "👑 NEXUS QUIZ — OWNER PANEL\n\n"
        "Boshqaruv markaziga xush kelibsiz.",
        reply_markup=owner_keyboard()
    )


@router.message(Command("add_admin"))
async def add_admin_command(message: Message):
    if not message.from_user or not is_owner(message.from_user.id):
        await message.answer("⛔ Faqat Primary Owner!")
        return

    parts = (message.text or "").split(maxsplit=2)

    if len(parts) < 3:
        await message.answer(
            "Format:\n"
            "/add_admin TELEGRAM_ID Ism Familiya\n\n"
            "Telegram ID — foydalanuvchining haqiqiy Telegram ID raqami bo'lishi kerak."
        )
        return

    try:
        target_id = int(parts[1])
        full_name = parts[2].strip()

        if target_id <= 0 or not full_name:
            raise ValueError("Noto'g'ri ma'lumot")

        await add_admin(
            actor_telegram_id=message.from_user.id,
            target_telegram_id=target_id,
            full_name=full_name,
        )

        await message.answer(
            "✅ ADMIN TAYINLANDI\n\n"
            f"Telegram ID: {target_id}\n"
            f"Ism: {full_name}"
        )

    except Exception as error:
        logger.exception("Admin tayinlashda xatolik")
        await message.answer(f"❌ Xatolik: {error}")


@router.message(Command("remove_admin"))
async def remove_admin_command(message: Message):
    if not message.from_user or not is_owner(message.from_user.id):
        await message.answer("⛔ Faqat Primary Owner!")
        return

    parts = (message.text or "").split()

    if len(parts) != 2:
        await message.answer(
            "Format:\n/remove_admin TELEGRAM_ID"
        )
        return

    try:
        target_id = int(parts[1])

        await remove_admin(
            actor_telegram_id=message.from_user.id,
            target_telegram_id=target_id,
        )

        await message.answer(
            "✅ Admin vakolati bekor qilindi.\n"
            f"Telegram ID: {target_id}"
        )

    except Exception as error:
        logger.exception("Adminni olib tashlashda xatolik")
        await message.answer(f"❌ Xatolik: {error}")


@router.message(Command("set_co_owner"))
async def set_co_owner_command(message: Message):
    if not message.from_user or not is_owner(message.from_user.id):
        await message.answer("⛔ Faqat Primary Owner!")
        return

    parts = (message.text or "").split(maxsplit=2)

    if len(parts) < 3:
        await message.answer(
            "Format:\n"
            "/set_co_owner TELEGRAM_ID Ism Familiya"
        )
        return

    try:
        target_id = int(parts[1])
        full_name = parts[2].strip()

        if target_id <= 0 or not full_name:
            raise ValueError("Noto'g'ri ma'lumot")

        await set_co_owner(
            actor_telegram_id=message.from_user.id,
            target_telegram_id=target_id,
            full_name=full_name,
        )

        await message.answer(
            "👑 CO-OWNER TAYINLANDI\n\n"
            f"Telegram ID: {target_id}\n"
            f"Ism: {full_name}"
        )

    except Exception as error:
        logger.exception("Co-owner tayinlashda xatolik")
        await message.answer(f"❌ Xatolik: {error}")


@router.message(Command("remove_co_owner"))
async def remove_co_owner_command(message: Message):
    if not message.from_user or not is_owner(message.from_user.id):
        await message.answer("⛔ Faqat Primary Owner!")
        return

    parts = (message.text or "").split()

    if len(parts) != 2:
        await message.answer(
            "Format:\n/remove_co_owner TELEGRAM_ID"
        )
        return

    try:
        target_id = int(parts[1])

        await remove_co_owner(
            actor_telegram_id=message.from_user.id,
            target_telegram_id=target_id,
        )

        await message.answer(
            "✅ Co-owner vakolati bekor qilindi.\n"
            f"Telegram ID: {target_id}"
        )

    except Exception as error:
        logger.exception("Co-owner olib tashlashda xatolik")
        await message.answer(f"❌ Xatolik: {error}")


async def show_approvals(message: Message, user_id: int):
    async with AsyncSessionLocal() as session:
        requests = await get_pending_requests(session, user_id)

        if not requests:
            await message.answer(
                "📋 TASDIQLASH MARKAZI\n\n"
                "Hozircha kutilayotgan so'rovlar yo'q.",
                reply_markup=owner_keyboard()
            )
            return

        await message.answer(
            f"📋 TASDIQLASH MARKAZI\n\n"
            f"Kutilayotgan so'rovlar: {len(requests)}",
            reply_markup=owner_keyboard()
        )

        for req in requests[:10]:
            await message.answer(
                f"🆔 So'rov ID: {req.id}\n"
                f"👤 Foydalanuvchi: {req.requester_telegram_id}\n"
                f"🔐 Ruxsat: {req.permission_code}\n"
                f"📌 Holat: {req.status}",
                reply_markup=approval_keyboard(req.id)
            )


async def show_admins(message: Message):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(User).where(
                User.role.in_(["ADMIN", "CO_OWNER"])
            ).order_by(User.role.asc(), User.telegram_id.asc())
        )

        users = result.scalars().all()

        if not users:
            await message.answer(
                "👥 ADMINLAR RO'YXATI\n\n"
                "Hozircha Admin yoki Co-owner yo'q.",
                reply_markup=owner_keyboard()
            )
            return

        text = "👥 ADMINLAR VA CO-OWNERLAR\n\n"

        for user in users[:40]:
            role_name = (
                "👑 CO-OWNER"
                if user.role == "CO_OWNER"
                else "🛡 ADMIN"
            )

            status = "Faol" if user.is_active else "Nofaol"

            text += (
                f"{role_name}\n"
                f"Ism: {user.full_name}\n"
                f"ID: {user.telegram_id}\n"
                f"Holat: {status}\n\n"
            )

        await message.answer(
            text[:4000],
            reply_markup=owner_keyboard()
        )


@router.callback_query(
    lambda c: c.data and c.data.startswith("owner_")
)
async def owner_callbacks(callback: CallbackQuery):
    if not callback.from_user or not is_owner(callback.from_user.id):
        await callback.answer("Ruxsat yo'q!", show_alert=True)
        return

    action = callback.data

    try:
        if action.startswith("owner_review:"):
            parts = action.split(":")

            if len(parts) != 3:
                await callback.answer(
                    "Noto'g'ri so'rov!",
                    show_alert=True
                )
                return

            decision = parts[1]

            if decision not in {"APPROVED", "REJECTED"}:
                await callback.answer(
                    "Noto'g'ri qaror!",
                    show_alert=True
                )
                return

            request_id = int(parts[2])

            async with AsyncSessionLocal() as session:
                request = await review_approval_request(
                    session=session,
                    actor_telegram_id=callback.from_user.id,
                    request_id=request_id,
                    decision=decision,
                )

            await callback.answer(
                "So'rov tasdiqlandi!"
                if decision == "APPROVED"
                else "So'rov rad etildi!",
                show_alert=True
            )

            if callback.message:
                result_text = (
                    "Ruxsat faollashtirildi."
                    if decision == "APPROVED"
                    else "Ruxsat berilmadi."
                )

                await callback.message.edit_text(
                    "📝 SO'ROV KO'RIB CHIQILDI\n\n"
                    f"ID: {request.id}\n"
                    f"Holat: {request.status}\n\n"
                    f"{result_text}"
                )

            return

        if action == "owner_home":
            await callback.message.answer(
                "👑 NEXUS QUIZ — OWNER PANEL",
                reply_markup=owner_keyboard()
            )

        elif action == "owner_stats":
            async with AsyncSessionLocal() as session:
                stats = await get_dashboard_stats(
                    session,
                    callback.from_user.id
                )

            await callback.message.answer(
                (
                    "📊 STATISTIKA\n\n"
                    f"👥 Jami foydalanuvchilar: {stats.get('total_users', 0)}\n"
                    f"📋 Kutilayotgan so'rovlar: {stats.get('pending_requests', 0)}"
                ),
                reply_markup=owner_keyboard()
            )

        elif action == "owner_approvals":
            await show_approvals(
                callback.message,
                callback.from_user.id
            )

        elif action == "owner_admins":
            await show_admins(callback.message)

        elif action == "owner_admin_help":
            await callback.message.answer(
                "⚙️ ADMIN BOSHQARUVI\n\n"
                "Admin qo'shish:\n"
                "/add_admin ID Ism Familiya\n\n"
                "Adminni olib tashlash:\n"
                "/remove_admin ID\n\n"
                "Adminlar ro'yxati uchun tegishli tugmani bosing.",
                reply_markup=owner_help_keyboard()
            )

        elif action == "owner_coowner_help":
            await callback.message.answer(
                "👑 CO-OWNER BOSHQARUVI\n\n"
                "Co-owner tayinlash:\n"
                "/set_co_owner ID Ism Familiya\n\n"
                "Co-owner vakolatini bekor qilish:\n"
                "/remove_co_owner ID\n\n"
                "Barcha amallar faqat Primary Owner tomonidan bajariladi.",
                reply_markup=owner_help_keyboard()
            )

        elif action == "owner_audit":
            async with AsyncSessionLocal() as session:
                logs = await get_recent_audit_logs(
                    session,
                    callback.from_user.id,
                    limit=15
                )

            if not logs:
                result = "Audit jurnalida yozuvlar yo'q."
            else:
                result = "📝 OXIRGI AUDIT YOZUVLARI\n\n"

                for log in logs:
                    result += (
                        f"Amal: {log.action}\n"
                        f"Kim: {log.actor_telegram_id}\n"
                        f"Kimga: {log.target_telegram_id}\n"
                        f"Tafsilot: {log.details or '-'}\n"
                        f"Vaqt: {log.created_at}\n\n"
                    )

            await callback.message.answer(
                result[:4000],
                reply_markup=owner_keyboard()
            )

        else:
            await callback.answer(
                "Noma'lum buyruq!",
                show_alert=True
            )
            return

        await callback.answer()

    except Exception:
        logger.exception("Owner panel amalida xatolik")

        await callback.answer(
            "Xatolik yuz berdi. Konsolni tekshiring.",
            show_alert=True
        )

