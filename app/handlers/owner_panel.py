
import logging

from aiogram import Router
from aiogram.exceptions import TelegramBadRequest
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
    get_ai_usage_stats,
    get_ai_usage_period_stats,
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


_owner_panel_messages: dict[int, int] = {}


async def open_owner_panel(message: Message):
    chat_id = message.chat.id
    panel_text = (
        chr(0x1F451) + " NEXUS QUIZ " + chr(0x2699) + " OWNER PANEL\n\n"
        "Boshqaruv markaziga xush kelibsiz."
    )

    old_id = _owner_panel_messages.get(chat_id)
    if old_id is not None:
        try:
            await message.bot.edit_message_text(
                chat_id=chat_id,
                message_id=old_id,
                text=panel_text,
                reply_markup=owner_keyboard(),
            )
            return
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc):
                return
            _owner_panel_messages.pop(chat_id, None)

    sent = await message.answer(
        panel_text,
        reply_markup=owner_keyboard(),
    )
    _owner_panel_messages[chat_id] = sent.message_id



def is_owner(user_id: int) -> bool:
    return user_id == OWNER_TELEGRAM_ID


def owner_keyboard():
    gear = chr(0x2699) + chr(0xFE0F)
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=gear, callback_data="owner_menu")]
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
    gear = chr(0x2699) + chr(0xFE0F)
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=gear, callback_data="owner_menu")],
        [InlineKeyboardButton(text=chr(0x1F3E0) + " Bosh menyu", callback_data="owner_home")],
    ])

@router.message(Command("owner"))
async def owner_command(message: Message):
    if not message.from_user or not is_owner(message.from_user.id):
        await message.answer("? Sizda bu panelga kirish huquqi yo'q.")
        return

    logger.info(
        "OWNER COMMAND RECEIVED: user_id=%s chat_id=%s",
        message.from_user.id,
        message.chat.id,
    )
    await open_owner_panel(message)
    logger.info("OWNER PANEL OPENED")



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
        await message.edit_text(
            "\U0001F4CB TASDIQLASH MARKAZI\n\n"
            "Hozircha kutilayotgan so'rovlar yo'q.",
            reply_markup=owner_help_keyboard()
        )
        return

    text = (
        "\U0001F4CB TASDIQLASH MARKAZI\n\n"
        f"Kutilayotgan so'rovlar: {len(requests)}\n\n"
    )
    buttons = [[InlineKeyboardButton(text="??", callback_data="owner_menu")]]

    for req in requests[:10]:
        text += (
            f"\U0001F194 So'rov ID: {req.id}\n"
            f"\U0001F464 Foydalanuvchi: {req.requester_telegram_id}\n"
            f"\U0001F511 Ruxsat: {req.permission_code}\n"
            f"\U0001F4CC Holat: {req.status}\n\n"
        )
        buttons.append([
            InlineKeyboardButton(
                text=f"\u2705 #{req.id} Tasdiqlash",
                callback_data=f"owner_review:APPROVED:{req.id}"
            ),
            InlineKeyboardButton(
                text=f"\u274C #{req.id} Rad etish",
                callback_data=f"owner_review:REJECTED:{req.id}"
            )
        ])

    buttons.append([InlineKeyboardButton(text="?? Bosh menyu", callback_data="owner_home")])

    await message.edit_text(
        text[:4000],
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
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
        text = (
            "\U0001F465 ADMINLAR RO'YXATI\n\n"
            "Hozircha Admin yoki Co-owner yo'q."
        )
    else:
        text = "\U0001F465 ADMINLAR VA CO-OWNERLAR\n\n"

        for user in users[:40]:
            role_name = (
                "\U0001F451 CO-OWNER"
                if user.role == "CO_OWNER"
                else "\U0001F6E1 ADMIN"
            )
            status = "Faol" if user.is_active else "Nofaol"
            text += (
                f"{role_name}\n"
                f"Ism: {user.full_name}\n"
                f"ID: {user.telegram_id}\n"
                f"Holat: {status}\n\n"
            )

    try:
        await message.edit_text(
            text[:4000],
            reply_markup=owner_help_keyboard()
        )
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise



def owner_menu_keyboard():
    gear = chr(0x2699) + chr(0xFE0F)
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=chr(0x1F4CA) + " Statistika", callback_data="owner_stats")],
        [InlineKeyboardButton(text=chr(0x1F916) + " AI sarfi", callback_data="owner_ai_usage")],
        [InlineKeyboardButton(text=chr(0x1F4CB) + " Tasdiqlash", callback_data="owner_approvals")],
        [InlineKeyboardButton(text=chr(0x1F465) + " Adminlar", callback_data="owner_admins")],
        [InlineKeyboardButton(text=chr(0x1F451) + " Co-owner", callback_data="owner_coowner_help")],
        [InlineKeyboardButton(text=chr(0x1F4DD) + " Audit", callback_data="owner_audit")],
        [InlineKeyboardButton(text=gear + " Admin boshqaruvi", callback_data="owner_admin_help")],
        [InlineKeyboardButton(text=chr(0x1F3E0) + " Bosh menyu", callback_data="owner_home")],
    ])


@router.callback_query(
    lambda c: c.data and c.data.startswith("owner_")
)

async def owner_callbacks(callback: CallbackQuery):
    if not callback.from_user or not is_owner(callback.from_user.id):
        await callback.answer("Ruxsat yo'q!", show_alert=True)
        return

    if not callback.message:
        await callback.answer()
        return

    action = callback.data

    try:
        if action.startswith("owner_review:"):
            parts = action.split(":")
            if len(parts) != 3 or parts[1] not in {"APPROVED", "REJECTED"}:
                await callback.answer("Noto'g'ri so'rov!", show_alert=True)
                return

            request_id = int(parts[2])

            async with AsyncSessionLocal() as session:
                request = await review_approval_request(
                    session=session,
                    actor_telegram_id=callback.from_user.id,
                    request_id=request_id,
                    decision=parts[1],
                )

            await callback.answer(
                "So'rov tasdiqlandi!" if parts[1] == "APPROVED"
                else "So'rov rad etildi!"
            )
            await show_approvals(callback.message, callback.from_user.id)
            return

        if action == "owner_menu":
            await callback.message.edit_text(
                chr(0x2699) + " OWNER BOSHQARUVI\n\nKerakli bo'limni tanlang:",
                reply_markup=owner_menu_keyboard()
            )

        elif action == "owner_home":
            await callback.message.edit_text(
                "?? NEXUS QUIZ ? OWNER PANEL\n\n"
                "Boshqaruv markaziga xush kelibsiz.",
                reply_markup=owner_keyboard()
            )

        elif action == "owner_stats":
            async with AsyncSessionLocal() as session:
                stats = await get_dashboard_stats(
                    session, callback.from_user.id
                )

            await callback.message.edit_text(
                "\U0001F4CA STATISTIKA\n\n"
                f"\U0001F465 Jami foydalanuvchilar: {stats.get('total_users', 0)}\n"
                f"\U0001F4CB Kutilayotgan so'rovlar: {stats.get('pending_requests', 0)}",
                reply_markup=owner_help_keyboard()
            )

        elif action == "owner_ai_usage":
            async with AsyncSessionLocal() as session:
                ai_stats = await get_ai_usage_stats(
                    session, callback.from_user.id
                )
                period_stats = await get_ai_usage_period_stats(
                    session, callback.from_user.id
                )

            result = (
                "\U0001F916 AI SARFI STATISTIKASI\n\n"
                f"\U0001F4CA Jami so'rovlar: {ai_stats['total_requests']}\n"
                f"\U0001F4E5 Prompt tokenlari: {ai_stats['prompt_tokens']:,}\n"
                f"\U0001F4E4 Javob tokenlari: {ai_stats['candidate_tokens']:,}\n"
                f"\U0001F9E0 Thought tokenlari: {ai_stats['thoughts_tokens']:,}\n"
                f"\U0001F522 Jami tokenlar: {ai_stats['total_tokens']:,}\n\n"
                "\U0001F4CB SO'ROV TURLARI\n"
            )

            for kind, count in ai_stats["kinds"].items():
                result += f"\u2022 {kind}: {count}\n"

            result += "\n\U0001F4CA MODELLAR BO'YICHA\n"
            for model, count, tokens in ai_stats["models"]:
                result += (
                    f"\u2022 {model}\n"
                    f"  So'rov: {count} | Token: {tokens:,}\n"
                )

            result += "\n\U0001F4C5 KUNLIK (7 KUN)\n"
            for day, count, tokens in period_stats["daily"]:
                result += f"\u2022 {day}: {count} so'rov | {tokens:,} token\n"

            result += "\n\U0001F4C6 OYLIK (6 OY)\n"
            for month, count, tokens in period_stats["monthly"]:
                result += f"\u2022 {month}: {count} so'rov | {tokens:,} token\n"

            await callback.message.edit_text(
                result[:4000],
                reply_markup=owner_help_keyboard()
            )

        elif action == "owner_approvals":
            await show_approvals(callback.message, callback.from_user.id)

        elif action == "owner_admins":
            await show_admins(callback.message)

        elif action == "owner_admin_help":
            await callback.message.edit_text(
                "\u2699 ADMIN BOSHQARUVI\n\n"
                "Admin qo'shish:\n"
                "/add_admin ID Ism Familiya\n\n"
                "Adminni olib tashlash:\n"
                "/remove_admin ID\n\n"
                "Adminlar ro'yxati uchun tegishli tugmani bosing.",
                reply_markup=owner_help_keyboard()
            )

        elif action == "owner_coowner_help":
            await callback.message.edit_text(
                "\U0001F451 CO-OWNER BOSHQARUVI\n\n"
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
                    session, callback.from_user.id, limit=15
                )

            if not logs:
                result = "Audit jurnalida yozuvlar yo'q."
            else:
                result = "\U0001F4DD OXIRGI AUDIT YOZUVLARI\n\n"
                for log in logs:
                    result += (
                        f"Amal: {log.action}\n"
                        f"Kim: {log.actor_telegram_id}\n"
                        f"Kimga: {log.target_telegram_id}\n"
                        f"Tafsilot: {log.details or '-'}\n"
                        f"Vaqt: {log.created_at}\n\n"
                    )

            await callback.message.edit_text(
                result[:4000],
                reply_markup=owner_help_keyboard()
            )

        else:
            await callback.answer("Noma'lum buyruq!", show_alert=True)
            return

        await callback.answer()

    except TelegramBadRequest as exc:
        if "message is not modified" in str(exc):
            await callback.answer("Ma'lumotlar allaqachon yangilangan.")
            return
        logger.exception("Owner panel Telegram xatoligi")
        await callback.answer("Amalni bajarishda xatolik yuz berdi.", show_alert=True)

    except Exception:
        logger.exception("Owner panel amalida xatolik")
        await callback.answer("Amalni bajarishda xatolik yuz berdi.", show_alert=True)

