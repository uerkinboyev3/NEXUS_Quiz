
import asyncio
import logging
import time
from uuid import uuid4
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.memory import SimpleEventIsolation
from app.states.quiz import QuizStates
import re
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    BotCommand,
    Message,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    CallbackQuery,
    PollAnswer,
)

from config import BOT_TOKEN
from handlers.files import is_supported_file, get_file_type
from handlers.reader import (
    DocumentReadError,
    MAX_FILE_SIZE_BYTES,
    read_file,
)
from ai_engine import generate_quiz
from app.services.ai_usage_service import record_ai_usage
from app.handlers.owner_panel import router as owner_router
from app.core.settings import OWNER_TELEGRAM_ID
from app.core.subscription_config import SUBSCRIPTION_LIMITS_ENABLED as SUBSCRIPTION_ENFORCEMENT_ENABLED
from app.services.owner_service import register_owner
from app.services.telegram_registration_service import register_user
from app.services.entitlement_service import get_effective_plan
from app.services.subscription_service import (
    reserve_quiz_generation,
    bind_usage_to_quiz_session,
    recover_reserved_usage_records,
    recover_stale_open_usage_records,
    complete_usage,
    fail_usage,
    finalize_usage_with_consumption,
    SubscriptionError,
    SubscriptionLimitError,
    get_active_subscription_plans,
)

from app.services.generation_guard import (
    generation_guard,
    GenerationConcurrencyExceeded,
    GenerationRateLimitExceeded,
)
from app.database.seed import seed_database
from app.database.subscription_seed import seed_subscription_plans
import app.database.database as database_module
from app.database.database import init_db
from app.services.quiz_tracking_service import (
    create_quiz_session,
    add_quiz_question,
    record_telegram_sent_count,
    record_poll_answer,
    get_attempt_progress,
    mark_quiz_session_ready,
    mark_quiz_session_failed,
    get_completed_attempt_users,
    finish_quiz_attempt,
    get_user_results,
    get_user_history,
    get_leaderboard,
)


async def _finalize_failed_generation_usage(
    usage_record_id: int | None,
    quiz_session_id: int | None,
    telegram_sent_count: int,
):
    """Xatolikdan keyin faqat Telegramga yuborilgan savollarni hisoblaydi."""

    if usage_record_id is None:
        return

    if quiz_session_id is None:
        await fail_usage(usage_record_id)
        return

    try:
        marked = await mark_quiz_session_failed(
            quiz_session_id,
            telegram_sent_count=telegram_sent_count,
        )
    except Exception:
        logging.exception(
            "Sessiya holatini yangilashda xatolik; recovery ishga tushadi."
        )
        marked = False

    if not marked:
        # READY bo'lishi mumkin: hech qachon uni FAILED qilib yoki
        # sarfini kamaytirib yubormaymiz. Recovery qayta tekshiradi.
        try:
            await recover_reserved_usage_records()
        except Exception:
            logging.exception("Usage recovery muvaffaqiyatsiz.")
        return

    try:
        await finalize_usage_with_consumption(
            usage_record_id=usage_record_id,
            quiz_session_id=quiz_session_id,
            consumed_questions=telegram_sent_count,
        )
    except Exception:
        # RESERVED qoladi; keyingi recovery PARTIAL sessiyani tekshiradi.
        logging.exception(
            "Partial usage yakunlanmadi; recovery keyin qayta urinadi."
        )



logging.basicConfig(level=logging.INFO)


bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(
    storage=MemoryStorage(),
    events_isolation=SimpleEventIsolation(),
)

# Owner panel router
dp.include_router(owner_router)


UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)

auto_finish_lock = asyncio.Lock()


def _ai_error_message(error):
    error_text = str(error).casefold()

    daily_limit_indicators = (
        "per day",
        "requests per day",
        "free_tier_requests",
        "daily limit",
    )
    if any(indicator in error_text for indicator in daily_limit_indicators):
        return (
            "⚠️ AI xizmatining kunlik limiti tugagan.\n\n"
            "Limit tiklangach qayta urinib ko'ring."
        )

    if (
        re.search(r"(?<!\d)429(?!\d)", error_text)
        or "resource_exhausted" in error_text
    ):
        return (
            "⚠️ AI xizmati vaqtincha juda ko'p so'rov qabul qilmoqda.\n\n"
            "Birozdan keyin qayta urinib ko'ring."
        )

    if any(term in error_text for term in (
        "deadline_exceeded",
        "unavailable",
    )) or re.search(r"(?<!\d)(503|504)(?!\d)", error_text):
        return (
            "⚠️ AI serveri vaqtincha javob bermayapti.\n\n"
            "Birozdan keyin qayta urinib ko'ring."
        )

    return (
        "❌ Test yaratishda texnik xatolik yuz berdi.\n\n"
        "Qisman test to'liq test sifatida yuborilmadi. "
        "Keyinroq qayta urinib ko'ring."
    )


def create_quiz_keyboard(draft_id: str):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="1. Faqat mavjud savollar",
                callback_data=f"mode:{draft_id}:existing",
            )],
            [InlineKeyboardButton(
                text="2. Mavjud va yangi savollar",
                callback_data=f"mode:{draft_id}:mixed",
            )],
            [InlineKeyboardButton(
                text="3. Faqat yangi savollar",
                callback_data=f"mode:{draft_id}:new",
            )],
        ]
    )


def create_count_keyboard(
    draft_id: str,
    max_questions: int = 100,
    allow_custom: bool = True,
):
    available_counts = [5, 10, 20, 30, 50, 100]
    counts = [count for count in available_counts if count <= max_questions]
    rows = []

    for index in range(0, len(counts), 2):
        row = [
            InlineKeyboardButton(
                text=f"{count} ta",
                callback_data=f"count:{draft_id}:{count}",
            )
            for count in counts[index:index + 2]
        ]
        rows.append(row)

    if allow_custom:
        rows.append([
            InlineKeyboardButton(
                text="O'zim kiritaman",
                callback_data=f"custom:{draft_id}",
            )
        ])

    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _get_question_count_policy(telegram_id: int) -> dict:
    """Savollar soni va qo'lda kiritish huquqini tarifdan aniqlaydi."""
    if not SUBSCRIPTION_ENFORCEMENT_ENABLED:
        return {"max_questions": 500, "allow_custom": True}

    plan = await get_effective_plan(telegram_id)
    max_questions = plan.get("max_questions_per_quiz")

    if (
        isinstance(max_questions, bool)
        or not isinstance(max_questions, int)
        or max_questions < 1
    ):
        raise ValueError("Tarifdagi savollar limiti noto'g'ri.")

    return {
        "max_questions": max_questions,
        "allow_custom": (
            plan.get("plan_code") != "FREE"
            or bool(plan.get("owner_bypass"))
        ),
    }


async def save_telegram_file(message: Message):
    document = message.document

    if not document:
        return None

    filename = Path(document.file_name or "file").name

    if not is_supported_file(filename):
        await message.answer(
            "Bu fayl turi qo'llab-quvvatlanmaydi."
        )
        return None

    if document.file_size and document.file_size > MAX_FILE_SIZE_BYTES:
        await message.answer(
            "Fayl hajmi 20 MB dan oshmasligi kerak."
        )
        return None

    safe_name = (
        f"{message.from_user.id}_"
        f"{document.file_unique_id}_{filename}"
    )

    file_path = UPLOAD_DIR / safe_name

    try:
        telegram_file = await bot.get_file(document.file_id)

        await bot.download_file(
            telegram_file.file_path,
            destination=file_path
        )

        return file_path

    except Exception:
        if file_path.exists():
            file_path.unlink()
        logging.exception("Telegram faylini yuklab olishda xatolik.")
        await message.answer(
            "Faylni yuklab olishda xatolik yuz berdi. Qayta urinib ko'ring."
        )
        return None


async def generate_for_user(
    message: Message,
    user_id: int,
    data: dict,
):
    try:
        lease = await generation_guard.acquire(user_id)

    except GenerationConcurrencyExceeded as error:
        await message.answer(
            "- Tarifingiz bir vaqtda maksimal "
            f"{error.limit} ta test yaratishga ruxsat beradi. "
            "Joriy vazifa tugagach qayta urinib ko'ring."
        )
        return

    except GenerationRateLimitExceeded as error:
        await message.answer(
            "- So'rovlar tezligi limitingizga yetdingiz. "
            f"{error.retry_after} soniyadan keyin qayta urinib ko'ring."
        )
        return

    except Exception:
        logging.exception(
            "Generation Guard tekshiruvida xatolik: user=%s",
            user_id,
        )
        await message.answer(
            "- Test yaratish imkoniyatini tekshirishda "
            "vaqtinchalik xatolik yuz berdi. Keyinroq qayta urinib ko'ring."
        )
        return

    try:
        await _generate_for_user(message, user_id, data)
    finally:
        try:
            await lease.release()
        except Exception:
            logging.exception(
                "Generation slotni bo'shatishda xatolik: user=%s",
                user_id,
            )



async def _generate_for_user(message: Message, user_id: int, data: dict):
    mode = data.get("choice")
    count = data.get("question_count")

    if not mode or not count:
        await message.answer(
            "Avval test rejimi va savollar sonini tanlang."
        )
        return

    try:
        if "text" in data:
            source_text = data["text"]
        else:
            file_path = Path(data["path"])
            try:
                source_text = await asyncio.to_thread(
                    read_file,
                    str(file_path),
                )
            finally:
                if file_path.exists():
                    file_path.unlink()

    except DocumentReadError as exc:
        await message.answer(f"❌ {exc}")
        return

    except Exception:
        logging.exception("Faylni o'qishda kutilmagan xato.")
        await message.answer(
            "❌ Faylni o'qib bo'lmadi. "
            "Fayl buzilgan yoki qo'llab-quvvatlanmaydi."
        )
        return

    usage_record_id = None
    quiz_session_id = None
    quiz_session_ready = False
    telegram_sent_count = 0
    ai_usage_tracker = []

    await message.answer(
        f"⏳ {count} ta savol tayyorlanmoqda.\n"
        "AI savollarni yaratadi va tekshiradi. "
        "Bu jarayon biroz vaqt olishi mumkin."
    )

    try:
        if SUBSCRIPTION_ENFORCEMENT_ENABLED:
            reservation = await reserve_quiz_generation(
                telegram_id=user_id,
                requested_questions=count,
                source_characters=len(source_text),
                idempotency_key=(
                    f"quiz:{user_id}:{message.chat.id}:"
                    f"{message.message_id}"
                ),
            )

            if reservation.already_exists:
                await message.answer(
                    "⏳ Bu so'rov avval qabul qilingan. "
                    "Iltimos, natijani kuting yoki yangi xabar yuboring."
                )
                return

            usage_record_id = reservation.usage_record_id

            logging.info(
                "Quiz usage reserved: user=%s, record=%s, plan=%s",
                user_id,
                usage_record_id,
                reservation.plan_code,
            )

        try:
            questions = await asyncio.to_thread(
                generate_quiz,
                source_text,
                mode,
                count,
                usage_tracker=ai_usage_tracker,
            )
        finally:
            if ai_usage_tracker:
                try:
                    await record_ai_usage(
                        message.from_user.id,
                        usage_record_id,
                        ai_usage_tracker,
                    )
                except Exception:
                    logger.exception("AI token sarfini bazaga yozishda xatolik")

        if not isinstance(questions, list) or len(questions) != count:
            raise RuntimeError(
                "AI talab qilingan miqdordagi savollarni "
                "tayyorlay olmadi."
            )

        valid_candidates = []

        for item in questions:
            if not isinstance(item, dict):
                continue

            options = item.get("options")
            correct = item.get("correct_index")

            if (
                item.get("needs_review") is False
                and isinstance(options, list)
                and len(options) == 4
                and all(
                    isinstance(option, str) and option.strip()
                    for option in options
                )
                and len({
                    option.strip().casefold()
                    for option in options
                }) == 4
                and isinstance(correct, int)
                and not isinstance(correct, bool)
                and correct in range(4)
                and isinstance(item.get("question"), str)
                and item["question"].strip()
            ):
                valid_candidates.append(item)

        if len(valid_candidates) != count:
            raise RuntimeError(
                "Sifat tekshiruvidan barcha savollar o'tmadi. "
                f"So'ralgan: {count}, "
                f"yaroqli: {len(valid_candidates)}."
            )

        subjects = {
            str(item.get("subject", "Aniqlanmagan")).strip()
            for item in valid_candidates
        }

        subject = (
            next(iter(subjects))
            if len(subjects) == 1
            else "Aralash fanlar"
        )

        quiz_session_id = await create_quiz_session(
            creator_telegram_id=user_id,
            chat_id=message.chat.id,
            subject=subject,
            title=str(data.get("filename") or "NEXUS Quiz"),
        )

        if usage_record_id is not None:
            await bind_usage_to_quiz_session(
                usage_record_id=usage_record_id,
                quiz_session_id=quiz_session_id,
            )

            logging.info(
                "Quiz usage linked: record=%s, quiz_session=%s",
                usage_record_id,
                quiz_session_id,
            )

        sent_count = 0

        await message.answer(
            "✅ Barcha savollar tekshiruvdan o'tdi.\n"
            "Test yuborilmoqda..."
        )

        for number, question in enumerate(
            valid_candidates,
            start=1,
        ):
            question_text = str(question.get("question", "")).strip()[:300]

            clean_options = []

            for option in question["options"]:
                raw_option = str(option).strip()
                cleaned_option = raw_option

                # Faqat variant boshidagi A), B., (C) kabi belgini olib tashlash.
                if (
                    len(raw_option) >= 3
                    and raw_option[0] == "("
                    and raw_option[1].upper() in "ABCD"
                    and raw_option[2] == ")"
                ):
                    candidate = raw_option[3:].strip()
                    if candidate:
                        cleaned_option = candidate

                elif (
                    len(raw_option) >= 2
                    and raw_option[0].upper() in "ABCD"
                    and raw_option[1] in ").:"
                ):
                    candidate = raw_option[2:].strip()
                    if candidate:
                        cleaned_option = candidate

                clean_options.append(cleaned_option[:100])

            if not question_text:
                raise RuntimeError(
                    f"{number}-savol matni bo'sh. Telegram poll yuborilmadi."
                )

            if len(clean_options) != 4 or not all(clean_options):
                raise RuntimeError(
                    f"{number}-savol variantlari noto'g'ri: "
                    f"{clean_options!r}"
                )

            correct_index = question["correct_index"]
            explanation = str(
                question.get("explanation", "")
            )[:200]

            sent_message = await bot.send_poll(
                chat_id=message.chat.id,
                question=question_text,
                options=clean_options,
                type="quiz",
                correct_option_id=correct_index,
                explanation=explanation or None,
                is_anonymous=False,
            )

            if sent_message.poll is None:
                raise RuntimeError(
                    "Telegram poll ID qaytarmadi."
                )

            # Telegram poll yuborildi; hisoblagichni darhol saqlaymiz.
            telegram_sent_count += 1

            recorded = await record_telegram_sent_count(quiz_session_id)
            if not recorded:
                raise RuntimeError(
                    "Telegram poll yuborildi, ammo hisoblagich saqlanmadi."
                )

            await add_quiz_question(
                quiz_session_id=quiz_session_id,
                poll_id=sent_message.poll.id,
                question_text=question_text,
                options=clean_options,
                correct_option_id=correct_index,
                explanation=explanation,
                position=number,
            )

            sent_count += 1
            await asyncio.sleep(1.1)

        if sent_count != count:
            raise RuntimeError(
                f"Telegramga {count} ta o'rniga "
                f"{sent_count} ta savol yuborildi."
            )

        quiz_session_ready = await mark_quiz_session_ready(
            quiz_session_id,
            expected_questions=count,
        )
        if not quiz_session_ready:
            raise RuntimeError(
                "Test sessiyasini READY holatiga o'tkazib bo'lmadi."
            )

        if usage_record_id is not None:
            completion_succeeded = False

            for attempt in range(1, 4):
                try:
                    await complete_usage(
                        usage_record_id=usage_record_id,
                        quiz_session_id=quiz_session_id,
                    )
                    completion_succeeded = True
                    break
                except Exception:
                    logging.exception(
                        "Usage completion failed: record=%s, attempt=%s/3",
                        usage_record_id,
                        attempt,
                    )
                    if attempt < 3:
                        await asyncio.sleep(attempt)

            if completion_succeeded:
                logging.info(
                    "Quiz usage completed: user=%s, record=%s",
                    user_id,
                    usage_record_id,
                )
            else:
                logging.error(
                    "Usage completion deferred to recovery: record=%s, quiz_session=%s",
                    usage_record_id,
                    quiz_session_id,
                )
                try:
                    recovered = await recover_reserved_usage_records()
                    logging.info(
                        "Immediate usage recovery completed: count=%s",
                        recovered,
                    )
                except Exception:
                    logging.exception(
                        "Immediate usage recovery failed; startup recovery will retry."
                    )

        completed_users = await get_completed_attempt_users(
            quiz_session_id
        )

        for completed_user_id in completed_users:
            await try_auto_finish_quiz(
                quiz_session_id,
                completed_user_id,
            )

        await message.answer(
            "🎉 Test savollari muvaffaqiyatli yuborildi!\n\n"
            f"Test ID: {quiz_session_id}\n"
            f"So'ralgan: {count} ta\n"
            f"Yuborilgan: {sent_count} ta\n\n"
            "Barcha javoblaringizni belgilab bo'lgach:\n"
            f"/finish_quiz {quiz_session_id}\n\n"
            "Shaxsiy natija: /my_results\n"
            "Testlar tarixi: /my_history"
        )

    except SubscriptionLimitError as error:
        if quiz_session_ready:
            logging.exception(
                "Test READY holatidan keyingi jarayonda xatolik."
            )
            await message.answer(
                "Test Telegramga yuborildi, ammo yakuniy jarayonda "
                "muammo yuz berdi. Administrator tekshirishi kerak."
            )
            return

        if quiz_session_id is not None:
            await _finalize_failed_generation_usage(
                usage_record_id=usage_record_id,
                quiz_session_id=quiz_session_id,
                telegram_sent_count=telegram_sent_count,
            )
            return
        logging.warning(
            "Subscription limit reached: user=%s, error=%s",
            user_id,
            error,
        )
        if usage_record_id is not None and not quiz_session_ready:
            try:
                await fail_usage(usage_record_id)
            except Exception:
                logging.exception(
                    "Subscription xatosida usage yozuvini FAILED qilishda xatolik."
                )

        if error.reason == "monthly_questions" and error.remaining == 0:
            limit_message = (
                "Oylik AI savollar limitingiz tugadi!\n\n"
                f"{error.plan_name or error.plan_code} tarifidagi barcha "
                "AI savollaringizdan foydalanib bo'ldingiz.\n\n"
                "Davom etish uchun pullik obunalardan birini tanlang."
            )
        elif error.reason == "monthly_questions":
            limit_message = (
                "Oylik AI savollar limitingiz yetarli emas.\n\n"
                f"Tarif: {error.plan_name or error.plan_code}\n"
                f"Oylik limit: {error.limit} ta\n"
                f"Ishlatilgan: {error.used} ta\n"
                f"Qolgan: {error.remaining} ta\n"
                f"So'ralgan: {error.requested} ta\n\n"
                "Savollar sonini kamaytiring yoki tarifni yangilang."
            )
        else:
            limit_message = f"Tarif bo'yicha xatolik: {error}"

        await message.answer(
            limit_message,
            reply_markup=create_subscription_keyboard(),
        )

    except SubscriptionError as error:
        if quiz_session_ready:
            logging.exception(
                "Test READY holatidan keyingi jarayonda xatolik."
            )
            await message.answer(
                "Test Telegramga yuborildi, ammo yakuniy jarayonda "
                "muammo yuz berdi. Administrator tekshirishi kerak."
            )
            return

        if quiz_session_id is not None:
            await _finalize_failed_generation_usage(
                usage_record_id=usage_record_id,
                quiz_session_id=quiz_session_id,
                telegram_sent_count=telegram_sent_count,
            )
            return
        logging.warning(
            "Subscription error: user=%s, error=%s",
            user_id,
            error,
        )
        if usage_record_id is not None and not quiz_session_ready:
            try:
                await fail_usage(usage_record_id)
            except Exception:
                logging.exception(
                    "Subscription xatosida usage yozuvini FAILED qilishda xatolik."
                )

        await message.answer(
            "⚠️ Obuna tizimida muammo yuz berdi.\n"
            f"Ma'lumot: {error}"
        )

    except Exception as error:
        if quiz_session_ready:
            logging.exception(
                "Test READY holatidan keyingi jarayonda xatolik."
            )
            await message.answer(
                "Test Telegramga yuborildi, ammo yakuniy jarayonda "
                "muammo yuz berdi. Administrator tekshirishi kerak."
            )
            return

        if quiz_session_id is not None:
            await _finalize_failed_generation_usage(
                usage_record_id=usage_record_id,
                quiz_session_id=quiz_session_id,
                telegram_sent_count=telegram_sent_count,
            )
            return
        logging.exception("Test yaratishda xatolik")

        if usage_record_id is not None and not quiz_session_ready:
            try:
                await fail_usage(usage_record_id)
            except Exception:
                logging.exception(
                    "Usage yozuvini FAILED qilishda xatolik."
                )

        await message.answer(_ai_error_message(error))


def create_subscription_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(
                text="- Tariflarni ko'rish",
                callback_data="subscription:plans",
            )
        ]]
    )


def _format_plan_price(amount, currency):
    if amount is None:
        return "Narx belgilanmagan"
    return f"{amount:,} {currency or 'UZS'}".replace(",", " ")


async def build_subscription_menu():
    plans = await get_active_subscription_plans()

    if not plans:
        return "Hozircha faol tariflar mavjud emas."

    lines = ["\U0001F48E NEXUS QUIZ | OBUNA TARIFLARI", ""]

    for plan in plans:
        lines.append(plan["name"].upper())

        if plan["description"]:
            lines.append(plan["description"])

        limit = plan["monthly_generation_limit"]
        limit_text = (
            f"{limit:,}".replace(",", " ")
            if limit is not None else "Cheksiz"
        )

        lines.append(f"\U0001F4CA Oylik AI savollar: {limit_text}")
        lines.append(
            f"\U0001F4DD Bir testda maksimal: "
            f"{plan['max_questions_per_quiz']} ta"
        )
        lines.append(
            f"\U0001F4C4 Manba hajmi: "
            f"{plan['max_source_characters']:,} belgi".replace(",", " ")
        )

        if plan["variants"]:
            lines.append("\U0001F4C5 Obuna muddatlari:")
            for variant in plan["variants"]:
                price = _format_plan_price(
                    variant["price_minor_units"],
                    variant["currency"] or plan["currency"],
                )
                lines.append(
                    f"{variant['duration_months']} oy: {price}"
                )
        else:
            lines.append(
                "\U0001F4B0 Narx: "
                + _format_plan_price(
                    plan["price_minor_units"], plan["currency"]
                )
            )

        lines.append("")

    lines.append(
        "Obunani to'lov orqali rasmiylashtirish keyingi bosqichda ulanadi."
    )
    return "\n".join(lines)


def create_main_menu_keyboard():
    return create_sections_keyboard()


def create_sections_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Test yaratish", callback_data="menu:create")],
        [InlineKeyboardButton(text="Tariflar", callback_data="menu:plans")],
        [
            InlineKeyboardButton(text="Natijalar", callback_data="menu:results"),
            InlineKeyboardButton(text="Testlar tarixi", callback_data="menu:history"),
        ],
        [InlineKeyboardButton(text="Reyting", callback_data="menu:leaderboard")],
        [InlineKeyboardButton(text="Yordam", callback_data="menu:help")],
        [InlineKeyboardButton(text="Bosh menyu", callback_data="menu:home")],
    ])


def create_back_keyboard(back_callback="menu:sections"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Orqaga", callback_data=back_callback)],
        [InlineKeyboardButton(text="- Bosh menyu", callback_data="menu:home")],
    ])


def create_plans_keyboard(plans):
    rows = []
    for plan in plans:
        if plan["code"] in ("FREE", "STANDARD", "PRO", "BUSINESS"):
            rows.append([InlineKeyboardButton(
                text=plan["name"],
                callback_data=f"subscription:plan:{plan['code']}",
            )])

    rows.extend([
        [InlineKeyboardButton(text="- Orqaga", callback_data="menu:sections")],
        [InlineKeyboardButton(text="- Bosh menyu", callback_data="menu:home")],
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_plan_details(plan):
    limit = plan["monthly_generation_limit"]
    limit_text = (
        f"{limit:,}".replace(",", " ")
        if limit is not None else "Cheksiz"
    )

    lines = [f"{plan['name'].upper()} TARIFI", ""]

    if plan["description"]:
        lines.extend([plan["description"], ""])

    lines.extend([
        f"Oylik AI savollar: {limit_text}",
        f"Bir testda maksimal: {plan['max_questions_per_quiz']} ta",
        f"Manba hajmi: {plan['max_source_characters']:,} belgi".replace(",", " "),
    ])

    if plan["variants"]:
        lines.extend(["", "Obuna muddatlari:"])
        for variant in plan["variants"]:
            price = _format_plan_price(
                variant["price_minor_units"],
                variant["currency"] or plan["currency"],
            )
            lines.append(f"{variant['duration_months']} oy: {price}")
    else:
        lines.extend([
            "",
            "- Narx: " + _format_plan_price(
                plan["price_minor_units"], plan["currency"]
            ),
        ])

    lines.extend([
        "",
        "Obunani to'lov orqali rasmiylashtirish keyingi bosqichda ulanadi.",
    ])
    return "\n".join(lines)


async def _show_plans(callback: CallbackQuery):
    if callback.message is None:
        await callback.answer()
        return

    try:
        plans = await get_active_subscription_plans()
        plans = [
            plan for plan in plans
            if plan["code"] in ("FREE", "STANDARD", "PRO", "BUSINESS")
        ]

        if not plans:
            await callback.message.edit_text(
                "Hozircha faol tariflar mavjud emas.",
                reply_markup=create_back_keyboard(),
            )
        else:
            await callback.message.edit_text(
                "O'ZINGIZGA MOS TARIFNI TANLANG.\n\n"
                "Tarif haqida batafsil ma'lumot olish uchun uning nomi yozilgan tugmani bosing.",
                reply_markup=create_plans_keyboard(plans),
            )
        await callback.answer()
    except Exception:
        logging.exception("Tariflar menyusini ochishda xatolik.")
        await callback.answer("Tariflarni yuklashda xatolik.", show_alert=True)


@dp.callback_query(F.data.startswith("menu:"))
async def menu_navigation_handler(callback: CallbackQuery):
    if callback.message is None:
        await callback.answer()
        return

    action = callback.data.split(":", 1)[1]

    try:
        if action == "sections":
            await callback.message.edit_text(
                "BOSHQA BO'LIMLAR",
                reply_markup=create_sections_keyboard(),
            )

        elif action in ("home", "create"):
            await callback.message.edit_text(
                "- NEXUS QUIZ | TEST YARATISH\n\n"
                "Test yaratish uchun matn yuboring yoki PDF, DOCX, TXT, XLSX faylini yuklang.",
                reply_markup=create_main_menu_keyboard(),
            )

        elif action == "help":
            await callback.message.edit_text(
                "YORDAM\n\n"
                "1. Matn yuboring yoki PDF, DOCX, TXT, XLSX faylini yuklang.\n"
                "2. Test turini tanlang.\n"
                "3. Savollar sonini belgilang.\n"
                "4. Bot testni tayyorlaydi va Telegram orqali yuboradi.",
                reply_markup=create_back_keyboard(),
            )

        elif action == "plans":
            await _show_plans(callback)
            return

        elif action == "results":
            results = await get_user_results(callback.from_user.id, limit=5)
            if not results:
                output = (
                    "Hozircha yakunlangan test natijalaringiz yo'q.\n"
                    "Testni tugatgach /finish_quiz TEST_ID yuboring."
                )
            else:
                lines = ["OXIRGI TEST NATIJALARI\n"]
                for index, item in enumerate(results, start=1):
                    lines.append(
                        f"{index}. {item['subject']} ? {item['score_percent']}%\n"
                        f"   To'g'ri: {item['correct_answers']}/{item['total_questions']}\n"
                        f"   Test ID: {item['session_id']}"
                    )
                output = "\n\n".join(lines)

            await callback.message.edit_text(
                output, reply_markup=create_back_keyboard()
            )

        elif action == "history":
            history = await get_user_history(callback.from_user.id, limit=10)
            if not history:
                output = "Testlar tarixi hozircha bo'sh."
            else:
                lines = ["TESTLAR TARIXI\n"]
                for index, item in enumerate(history, start=1):
                    status = (
                        "Yakunlangan"
                        if item["status"] == "SUBMITTED"
                        else "Jarayonda"
                    )
                    lines.append(
                        f"{index}. {item['subject']}\n"
                        f"   Holat: {status}\n"
                        f"   Ball: {item['score_percent']}%\n"
                        f"   Test ID: {item['session_id']}"
                    )
                output = "\n\n".join(lines)

            await callback.message.edit_text(
                output, reply_markup=create_back_keyboard()
            )

        elif action == "leaderboard":
            rows = await get_leaderboard(limit=10)
            if not rows:
                output = "Reyting hozircha bo'sh. Birinchi bo'lib test topshiring!"
            else:
                lines = ["- NEXUS QUIZ | TOP 10\n"]
                for rank, item in enumerate(rows, start=1):
                    lines.append(
                        f"{rank}. Ishtirokchi ? {item['average_score']}% o'rtacha\n"
                        f"   Yakunlangan testlar: {item['attempt_count']}"
                    )
                output = "\n\n".join(lines)

            await callback.message.edit_text(
                output, reply_markup=create_back_keyboard()
            )

        else:
            await callback.answer("Noma'lum bo'lim.", show_alert=True)
            return

        await callback.answer()

    except Exception:
        logging.exception("Menyu bo'limini ochishda xatolik: %s", action)
        await callback.answer("Bo'limni ochishda xatolik yuz berdi.", show_alert=True)


@dp.callback_query(F.data.startswith("subscription:plan:"))
async def subscription_plan_detail_handler(callback: CallbackQuery):
    if callback.message is None:
        await callback.answer()
        return

    code = callback.data.rsplit(":", 1)[-1]
    if code not in ("FREE", "STANDARD", "PRO", "BUSINESS"):
        await callback.answer("Noto'g'ri tarif.", show_alert=True)
        return

    try:
        plans = await get_active_subscription_plans()
        plan = next(
            (item for item in plans if item["code"] == code),
            None,
        )

        if plan is None:
            await callback.message.edit_text(
                "Bu tarif hozircha faol emas.",
                reply_markup=create_back_keyboard("menu:plans"),
            )
        else:
            await callback.message.edit_text(
                build_plan_details(plan),
                reply_markup=create_back_keyboard("menu:plans"),
            )

        await callback.answer()
    except Exception:
        logging.exception("Tarif tafsilotlarini ochishda xatolik.")
        await callback.answer("Tarifni yuklashda xatolik.", show_alert=True)


@dp.callback_query(F.data == "subscription:plans")
async def subscription_plans_handler(callback: CallbackQuery):
    await _show_plans(callback)


# START
@dp.message(CommandStart())
async def start_handler(message: Message, state: FSMContext):
    user = message.from_user

    if user is None:
        return

    await state.clear()

    if user.id == OWNER_TELEGRAM_ID:
        await register_owner(
            full_name=user.full_name,
            username=user.username
        )
        await message.answer(
            "👑 Assalomu alaykum, loyiha egasi!\n\n"
            "NEXUS QUIZ Owner Panel faol.\n"
            "Boshqaruv uchun /owner buyrug'ini yuboring."
        )
        return

    try:
        await register_user(
            telegram_id=user.id,
            full_name=user.full_name,
            username=user.username,
        )
    except Exception:
        logging.exception("Foydalanuvchini ro'yxatdan o'tkazishda xato.")
        await message.answer(
            "Ro'yxatdan o'tkazishda xatolik yuz berdi. "
            "Iltimos, birozdan keyin qayta urinib ko'ring."
        )
        return

    await message.answer(
        "Assalomu alaykum!\n\n"
        "NEXUS QUIZ - TEST YARATISH\n\n"
        "Test yaratish uchun matn yuboring yoki PDF, DOCX, TXT, XLSX faylini yuklang.",
        reply_markup=create_main_menu_keyboard(),
    )


# DOCUMENT
@dp.message(F.document)
async def document_handler(message: Message, state: FSMContext):
    if message.from_user is None:
        return

    await state.clear()

    file_path = await save_telegram_file(message)
    if file_path is None:
        return

    filename = file_path.name.split("_", 2)[-1]

    try:
        source_text = await asyncio.to_thread(read_file, str(file_path))
        if not isinstance(source_text, str) or len(source_text.strip()) < 10:
            await message.answer("Fayldan yetarli matn topilmadi.")
            return
    except DocumentReadError as exc:
        await message.answer(str(exc))
        return
    except Exception:
        logging.exception("Hujjatni o'qishda kutilmagan xato.")
        await message.answer(
            "Faylni o'qib bo'lmadi. "
            "Fayl buzilgan yoki qo'llab-quvvatlanmaydi."
        )
        return
    finally:
        if file_path.exists():
            file_path.unlink()

    draft_id = uuid4().hex[:12]

    await state.update_data(
        draft_id=draft_id,
        created_at=time.time(),
        user_id=message.from_user.id,
        chat_id=message.chat.id,
        text=source_text,
        filename=filename,
        type=get_file_type(filename),
        status="WAITING_FOR_MODE",
    )
    await state.set_state(QuizStates.waiting_for_mode)

    await message.answer(
        f"Fayl saqlandi!\n\n"
        f"Nomi: {filename}\n\n"
        "Qanday test tayyorlaymiz?",
        reply_markup=create_quiz_keyboard(draft_id),
    )


# PHOTO: OCR hali ulanmagan, shuning uchun yuklab olinmaydi.
@dp.message(F.photo)
async def photo_handler(message: Message):
    await message.answer(
        "Rasm yuborildi.\n"
        "Rasmdan matn o'qish (OCR) hozircha ulanmagan.\n\n"
        "PDF, DOCX, TXT yoki XLSX yuboring."
    )


DRAFT_TTL_SECONDS = 15 * 60


def is_draft_expired(data: dict) -> bool:
    created_at = data.get("created_at")

    if not isinstance(created_at, (int, float)) or isinstance(created_at, bool):
        return True

    age = time.time() - created_at
    return age < 0 or age >= DRAFT_TTL_SECONDS


async def validate_draft_callback(
    callback: CallbackQuery,
    state: FSMContext,
    draft_id: str,
    expected_state,
):
    if callback.message is None:
        await callback.answer("Xabar topilmadi.", show_alert=True)
        return None

    data = await state.get_data()
    current_state = await state.get_state()

    if data.get("draft_id") == draft_id and is_draft_expired(data):
        await state.clear()
        await callback.answer(
            "Sessiya muddati tugagan. Matn yoki faylni qayta yuboring.",
            show_alert=True,
        )
        return None

    if (
        data.get("draft_id") != draft_id
        or data.get("user_id") != callback.from_user.id
        or data.get("chat_id") != callback.message.chat.id
        or current_state != expected_state.state
    ):
        await callback.answer(
            "Bu tugma eskirgan yoki boshqa sessiyaga tegishli.",
            show_alert=True,
        )
        return None

    return data


# QUIZ MODE
@dp.callback_query(F.data.startswith("mode:"))
async def quiz_choice_handler(callback: CallbackQuery, state: FSMContext):
    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer("Noto'g'ri tugma.", show_alert=True)
        return

    _, draft_id, mode = parts
    if mode not in {"existing", "mixed", "new"}:
        await callback.answer("Noto'g'ri test rejimi.", show_alert=True)
        return

    data = await validate_draft_callback(
        callback, state, draft_id, QuizStates.waiting_for_mode
    )
    if data is None:
        return

    try:
        policy = await _get_question_count_policy(callback.from_user.id)
    except Exception:
        logging.exception("Savollar limiti aniqlanmadi.")
        await callback.answer(
            "Tarif ma'lumotini olishda xatolik. Keyinroq urinib ko'ring.",
            show_alert=True,
        )
        return

    choices = {
        "existing": "Faqat mavjud savollar",
        "mixed": "Mavjud savollar va yangi savollar",
        "new": "Faqat yangi savollar",
    }

    await state.update_data(choice=mode, status="WAITING_FOR_COUNT")
    await state.set_state(QuizStates.waiting_for_count)
    await callback.answer("Tanlov qabul qilindi!")

    await callback.message.edit_text(
        f"Tanlov: {choices[mode]}\n\n"
        "Nechta savol tayyorlaymiz?",
        reply_markup=create_count_keyboard(
            draft_id,
            max_questions=policy["max_questions"],
            allow_custom=policy["allow_custom"],
        ),
    )


# QUESTION COUNT
@dp.callback_query(F.data.startswith("count:"))
async def count_choice_handler(callback: CallbackQuery, state: FSMContext):
    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer("Noto'g'ri tugma.", show_alert=True)
        return

    _, draft_id, raw_count = parts

    try:
        count = int(raw_count)
    except ValueError:
        await callback.answer("Savollar soni noto'g'ri.", show_alert=True)
        return

    data = await validate_draft_callback(
        callback, state, draft_id, QuizStates.waiting_for_count
    )
    if data is None:
        return

    try:
        policy = await _get_question_count_policy(callback.from_user.id)
    except Exception:
        logging.exception("Savollar limiti aniqlanmadi.")
        await callback.answer(
            "Tarif ma'lumotini olishda xatolik. Keyinroq urinib ko'ring.",
            show_alert=True,
        )
        return

    if count not in {5, 10, 20, 30, 50, 100} or count > policy["max_questions"]:
        await callback.answer(
            f"Sizning tarifingizda eng ko'pi {policy['max_questions']} ta savol mumkin.",
            show_alert=True,
        )
        return

    await state.update_data(
        question_count=count,
        status="GENERATING",
    )
    await state.set_state(QuizStates.generating)

    try:
        await callback.answer("Savollar soni tanlandi!")
        await callback.message.edit_text(
            f"Savollar soni: {count} ta\nAI test tayyorlashni boshlaydi."
        )

        data = await state.get_data()
        await generate_for_user(
            callback.message,
            callback.from_user.id,
            data,
        )
    finally:
        await state.clear()


# CUSTOM QUESTION COUNT
@dp.callback_query(F.data.startswith("custom:"))
async def custom_count_handler(callback: CallbackQuery, state: FSMContext):
    parts = (callback.data or "").split(":")
    if len(parts) != 2:
        await callback.answer("Noto'g'ri tugma.", show_alert=True)
        return

    _, draft_id = parts

    data = await validate_draft_callback(
        callback, state, draft_id, QuizStates.waiting_for_count
    )
    if data is None:
        return

    try:
        policy = await _get_question_count_policy(callback.from_user.id)
    except Exception:
        logging.exception("Savollar limiti aniqlanmadi.")
        await callback.answer(
            "Tarif ma'lumotini olishda xatolik. Keyinroq urinib ko'ring.",
            show_alert=True,
        )
        return

    if not policy["allow_custom"]:
        await callback.answer(
            "Savollar sonini qo'lda kiritish pullik tariflarda mavjud.",
            show_alert=True,
        )
        return

    await state.set_state(QuizStates.waiting_for_custom_count)
    await callback.answer()

    await callback.message.answer(
        "Savollar sonini raqam bilan yuboring.\n"
        "Masalan: 7\n\n"
        f"1 dan {policy['max_questions']} gacha son kiriting."
    )


# TEXT
@dp.message(F.text & ~F.text.startswith("/"))
async def text_handler(message: Message, state: FSMContext):
    if message.from_user is None or message.text is None:
        return

    text = message.text.strip()
    current_state = await state.get_state()

    # Custom count kiritish
    if current_state == QuizStates.waiting_for_custom_count.state:
        data = await state.get_data()

        if is_draft_expired(data):
            await state.clear()
            await message.answer(
                "Sessiya muddati tugagan. Matn yoki faylni qayta yuboring."
            )
            return

        try:
            count = int(text)
        except ValueError:
            await message.answer("Iltimos, faqat raqam kiriting.")
            return

        if (
            data.get("user_id") != message.from_user.id
            or data.get("chat_id") != message.chat.id
            or not data.get("draft_id")
        ):
            await state.clear()
            await message.answer("Sessiya eskirgan. Matn yoki faylni qayta yuboring.")
            return

        try:
            policy = await _get_question_count_policy(message.from_user.id)
        except Exception:
            logging.exception("Savollar limiti aniqlanmadi.")
            await message.answer(
                "Tarif ma'lumotini olishda xatolik. Keyinroq urinib ko'ring."
            )
            return

        if not policy["allow_custom"]:
            await state.clear()
            await message.answer(
                "Savollar sonini qo'lda kiritish pullik tariflarda mavjud."
            )
            return

        if not 1 <= count <= policy["max_questions"]:
            await message.answer(
                f"Tarifingiz bo'yicha 1 dan {policy['max_questions']} gacha "
                "savol kiritishingiz mumkin."
            )
            return

        await state.update_data(
            question_count=count,
            status="GENERATING",
        )
        await state.set_state(QuizStates.generating)

        data = await state.get_data()
        try:
            await generate_for_user(message, message.from_user.id, data)
        finally:
            await state.clear()
        return

    # Generatsiya vaqtida yangi matn bilan joriy jarayonni buzmaslik
    if current_state == QuizStates.generating.state:
        await message.answer("Test tayyorlanmoqda. Iltimos, kuting.")
        return

    if len(text) < 10:
        await message.answer(
            "Savollarni yoki mavzuni matn ko'rinishida yuboring."
        )
        return

    await state.clear()
    draft_id = uuid4().hex[:12]

    await state.update_data(
        draft_id=draft_id,
        created_at=time.time(),
        user_id=message.from_user.id,
        chat_id=message.chat.id,
        text=text,
        filename="Telegram matni",
        type="Matn",
        status="WAITING_FOR_MODE",
    )
    await state.set_state(QuizStates.waiting_for_mode)

    await message.answer(
        "Matn qabul qilindi!\n\n"
        "Qanday test tayyorlaymiz?",
        reply_markup=create_quiz_keyboard(draft_id),
    )


async def try_auto_finish_quiz(quiz_session_id: int, user_id: int):
    async with auto_finish_lock:
        progress = await get_attempt_progress(quiz_session_id, user_id)

        if progress is None:
            return

        if progress["quiz_status"] != "READY":
            return

        if progress["status"] != "IN_PROGRESS":
            return

        if progress["total"] <= 0 or progress["answered"] < progress["total"]:
            return

        result = await finish_quiz_attempt(quiz_session_id, user_id)
        if result is None:
            return

        text = (
            "🎉 TEST AVTOMATIK YAKUNLANDI!\n\n"
            f"Fan: {result['subject']}\n"
            f"Test ID: {result['session_id']}\n\n"
            f"✅ To'g'ri: {result['correct_answers']}\n"
            f"❌ Noto'g'ri: {result['incorrect_answers']}\n"
            f"➖ Javobsiz: {result['unanswered_answers']}\n\n"
            f"📊 Natija: {result['score_percent']}%\n\n"
            "/my_results — shaxsiy natijalar\n"
            "/my_history — testlar tarixi"
        )

        try:
            await bot.send_message(chat_id=user_id, text=text)
        except Exception:
            logging.exception(
                "Natija saqlandi, lekin shaxsiy xabar yuborilmadi."
            )


# TELEGRAM POLL ANSWERS
@dp.poll_answer()
async def poll_answer_handler(poll_answer: PollAnswer):
    user = poll_answer.user
    if user is None:
        return

    try:
        quiz_id = await record_poll_answer(
            poll_id=poll_answer.poll_id,
            user_telegram_id=user.id,
            user_full_name=user.full_name,
            option_ids=poll_answer.option_ids,
        )

        if quiz_id:
            logging.info("Quiz javobi saqlandi. User ID: %s", user.id)
            await try_auto_finish_quiz(quiz_id, user.id)

    except Exception:
        logging.exception("Telegram quiz javobini qayta ishlashda xato.")


@dp.message(Command("finish_quiz"))
async def finish_quiz_handler(message: Message):
    user = message.from_user

    if user is None:
        return

    parts = (message.text or "").split()

    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer(
            "Buyruq formati: /finish_quiz TEST_ID"
        )
        return

    quiz_id = int(parts[1])

    if quiz_id <= 0:
        await message.answer("Test ID noto'g'ri.")
        return

    try:
        result = await finish_quiz_attempt(quiz_id, user.id)

        if result is None:
            await message.answer(
                "Bu test uchun javoblaringiz topilmadi. "
                "Avval test savollariga javob bering."
            )
            return

        await message.answer(
            "🏁 TEST NATIJASI\n\n"
            f"Fan: {result['subject']}\n"
            f"Test: {result['title']}\n"
            f"Test ID: {result['session_id']}\n\n"
            f"✅ To'g'ri: {result['correct_answers']}\n"
            f"❌ Noto'g'ri: {result['incorrect_answers']}\n"
            f"➖ Javobsiz: {result['unanswered_answers']}\n\n"
            f"📊 Natija: {result['score_percent']}%\n\n"
            "Shaxsiy natijalar: /my_results\n"
            "Testlar tarixi: /my_history"
        )

    except Exception:
        logging.exception("Test natijasini yakunlashda xato.")
        await message.answer(
            "Natijani hisoblashda xatolik yuz berdi."
        )


@dp.message(Command("my_results"))
async def my_results_handler(message: Message):
    user = message.from_user

    if user is None:
        return

    try:
        results = await get_user_results(user.id, limit=5)

        if not results:
            await message.answer(
                "Hozircha yakunlangan test natijalaringiz yo'q.\n"
                "Testni tugatgach /finish_quiz TEST_ID yuboring."
            )
            return

        lines = ["📊 OXIRGI TEST NATIJALARI\n"]

        for index, item in enumerate(results, start=1):
            lines.append(
                f"{index}. {item['subject']} — {item['score_percent']}%\n"
                f"   To'g'ri: {item['correct_answers']}/"
                f"{item['total_questions']}\n"
                f"   Test ID: {item['session_id']}"
            )

        await message.answer("\n\n".join(lines))

    except Exception:
        logging.exception("Shaxsiy natijalarni olishda xato.")
        await message.answer("Natijalarni olishda xatolik yuz berdi.")


@dp.message(Command("my_history"))
async def my_history_handler(message: Message):
    user = message.from_user

    if user is None:
        return

    try:
        history = await get_user_history(user.id, limit=10)

        if not history:
            await message.answer("Testlar tarixi hozircha bo'sh.")
            return

        lines = ["📚 TESTLAR TARIXI\n"]

        for index, item in enumerate(history, start=1):
            status = (
                "Yakunlangan"
                if item["status"] == "SUBMITTED"
                else "Jarayonda"
            )

            lines.append(
                f"{index}. {item['subject']}\n"
                f"   Holat: {status}\n"
                f"   Ball: {item['score_percent']}%\n"
                f"   Test ID: {item['session_id']}"
            )

        await message.answer("\n\n".join(lines))

    except Exception:
        logging.exception("Test tarixini olishda xato.")
        await message.answer("Test tarixini olishda xatolik yuz berdi.")


@dp.message(Command("leaderboard"))
async def leaderboard_handler(message: Message):
    try:
        rows = await get_leaderboard(limit=10)

        if not rows:
            await message.answer(
                "🏆 Reyting hozircha bo'sh. "
                "Birinchi bo'lib test topshiring!"
            )
            return

        lines = ["🏆 NEXUS QUIZ — TOP 10\n"]

        for rank, item in enumerate(rows, start=1):
            # Reytingda foydalanuvchi ismi va Telegram ID ko'rsatilmaydi.
            lines.append(
                f"{rank}. Ishtirokchi — "
                f"{item['average_score']}% o'rtacha\n"
                f"   Yakunlangan testlar: {item['attempt_count']}"
            )

        await message.answer("\n\n".join(lines))

    except Exception:
        logging.exception("Reytingni olishda xato.")
        await message.answer("Reytingni olishda xatolik yuz berdi.")


async def main():
    print("NEXUS Quiz ishga tushmoqda...")

    try:
        # 1. Database jadvallarini tayyorlash
        await init_db()
        print("Database tayyor!")

        # 2. Rollar va ruxsatlarni yaratish
        await seed_database()
        print("Rollar va ruxsatlar tayyor!")

        # 3. Obuna tariflarini yaratish
        await seed_subscription_plans()
        print("Obuna tariflari tayyor!")

        # 4. READY testlarga tegishli qolib ketgan usage yozuvlarini tiklash
        try:
            recovered_count = await recover_reserved_usage_records()
            logging.info(
                "Startup subscription recovery: %s ta yozuv tiklandi.",
                recovered_count,
            )
            print(f"Subscription recovery: {recovered_count} ta yozuv tiklandi.")
        except Exception:
            logging.exception("Startup subscription recovery bajarilmadi.")

        # 4.1. Faqat startupda eskirgan OPEN sessiyalarni tiklash.
        try:
            stale_recovered = await recover_stale_open_usage_records(
                stale_after_minutes=10
            )
            logging.info(
                "Startup stale OPEN recovery: %s ta yozuv tiklandi.",
                stale_recovered,
            )
            print(f"Stale OPEN recovery: {stale_recovered} ta yozuv tiklandi.")
        except Exception:
            logging.exception("Stale OPEN recovery bajarilmadi.")

        # NEXUS Telegram Menu
        commands = [
            BotCommand(command="start", description="NEXUS bosh menyusi"),
            BotCommand(command="finish_quiz", description="Testni yakunlash"),
            BotCommand(command="my_results", description="Natijalarim"),
            BotCommand(command="my_history", description="Testlar tarixi"),
            BotCommand(command="leaderboard", description="Reyting"),
            BotCommand(command="owner", description="Owner boshqaruvi"),
        ]
        await bot.set_my_commands(commands)
        print("NEXUS Menu sozlandi!")

        # 5. Telegram botni ishga tushirish
        print("Telegram bot ishga tushmoqda...")
        await dp.start_polling(bot, close_bot_session=False)

    finally:
        try:
            await bot.session.close()
        finally:
            await database_module.engine.dispose()



if __name__ == "__main__":
    asyncio.run(main())
