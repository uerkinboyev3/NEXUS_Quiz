
import asyncio
import logging
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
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
from app.handlers.owner_panel import router as owner_router
from app.core.settings import OWNER_TELEGRAM_ID
from app.services.owner_service import register_owner
from app.services.telegram_registration_service import register_user
from app.database.seed import seed_database
from app.database.database import init_db
from app.services.quiz_tracking_service import (
    create_quiz_session,
    add_quiz_question,
    record_poll_answer,
    get_attempt_progress,
    mark_quiz_session_ready,
    get_completed_attempt_users,
    finish_quiz_attempt,
    get_user_results,
    get_user_history,
    get_leaderboard,
)


logging.basicConfig(level=logging.INFO)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# Owner panel router
dp.include_router(owner_router)


UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)

user_files = {}
awaiting_custom_count = set()
auto_finish_lock = asyncio.Lock()


def create_quiz_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="1️⃣ Faqat mavjud savollar",
                callback_data="existing"
            )],
            [InlineKeyboardButton(
                text="2️⃣ Mavjud + yangi savollar",
                callback_data="mixed"
            )],
            [InlineKeyboardButton(
                text="3️⃣ Faqat yangi savollar",
                callback_data="new"
            )],
        ]
    )


def create_count_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="5 ta",
                    callback_data="count_5",
                ),
                InlineKeyboardButton(
                    text="10 ta",
                    callback_data="count_10",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="20 ta",
                    callback_data="count_20",
                ),
                InlineKeyboardButton(
                    text="30 ta",
                    callback_data="count_30",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="50 ta",
                    callback_data="count_50",
                ),
                InlineKeyboardButton(
                    text="100 ta",
                    callback_data="count_100",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="✏️ O'zim kiritaman",
                    callback_data="custom_count",
                )
            ],
        ]
    )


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

    telegram_file = await bot.get_file(document.file_id)

    await bot.download_file(
        telegram_file.file_path,
        destination=file_path
    )

    return file_path


async def generate_for_user(message: Message, user_id: int):
    data = user_files.get(user_id)

    if not data:
        await message.answer("Avval fayl yoki matn yuboring.")
        return

    mode = data.get("choice")
    count = data.get("question_count")

    if not mode or not count:
        await message.answer(
            "Avval test rejimi va savollar sonini tanlang."
        )
        return

    await message.answer(
        f"⏳ {count} ta savol tayyorlanmoqda.\\n"
        "AI savollarni yaratadi va tekshiradi. "
        "Bu jarayon biroz vaqt olishi mumkin."
    )

    try:
        if "text" in data:
            source_text = data["text"]
        else:
            file_path = Path(data["path"])
            source_text = await asyncio.to_thread(read_file, str(file_path))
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

    try:

        questions = await asyncio.to_thread(
            generate_quiz,
            source_text,
            mode,
            count,
        )

        if not isinstance(questions, list) or len(questions) != count:
            await message.answer(
                "❌ AI talab qilingan miqdordagi savollarni "
                "tayyorlay olmadi. Qisman test yuborilmadi."
            )
            return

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
            await message.answer(
                "❌ Sifat tekshiruvidan barcha savollar o'tmadi.\n\n"
                f"So'ralgan: {count} ta\n"
                f"Yaroqli: {len(valid_candidates)} ta\n"
                "Qisman test yuborilmadi."
            )
            return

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

        sent_count = 0

        await message.answer(
            "✅ Barcha savollar tekshiruvdan o'tdi.\n"
            "Test yuborilmoqda..."
        )

        for number, question in enumerate(
            valid_candidates, start=1
        ):
            question_text = question["question"][:300]

            clean_options = [
                str(option).split(")", 1)[-1].strip()[:100]
                for option in question["options"]
            ]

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

        await mark_quiz_session_ready(quiz_session_id)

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

    except Exception as error:
        logging.exception("Test yaratishda xatolik")

        error_text = str(error).upper()

        if any(term in error_text for term in (
            "RESOURCE_EXHAUSTED", "QUOTA", "KVOTA", "429"
        )):
            user_message = (
                "⚠️ AI xizmatining kunlik limiti tugagan.\\n\\n"
                "Limit tiklangach qayta urinib ko'ring."
            )

        elif any(term in error_text for term in (
            "503", "504", "DEADLINE_EXCEEDED", "UNAVAILABLE"
        )):
            user_message = (
                "⚠️ AI serveri vaqtincha javob bermayapti.\\n\\n"
                "Birozdan keyin qayta urinib ko'ring."
            )

        else:
            user_message = (
                "❌ Test yaratishda texnik xatolik yuz berdi.\\n\\n"
                "Qisman test to'liq test sifatida yuborilmadi. "
                "Keyinroq qayta urinib ko'ring."
            )

        await message.answer(user_message)


# START
@dp.message(CommandStart())
async def start_handler(message: Message):
    user = message.from_user

    if user is None:
        return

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
        "Assalomu alaykum! 👋\n\n"
        "NEXUS Quiz botiga xush kelibsiz! 🚀\n\n"
        "Hozircha Word (DOCX) fayli yoki oddiy matn yuboring."
    )


# DOCUMENT
@dp.message(F.document)
async def document_handler(message: Message):
    file_path = await save_telegram_file(message)

    if file_path is None:
        return

    filename = file_path.name.split("_", 2)[-1]

    try:
        source_text = await asyncio.to_thread(read_file, str(file_path))
    except DocumentReadError as exc:
        await message.answer(f"❌ {exc}")
        return
    except Exception:
        logging.exception("Hujjatni o'qishda kutilmagan xato.")
        await message.answer(
            "❌ Faylni o'qib bo'lmadi. "
            "Fayl buzilgan yoki qo'llab-quvvatlanmaydi."
        )
        return
    finally:
        if file_path.exists():
            file_path.unlink()

    user_files[message.from_user.id] = {
        "text": source_text,
        "filename": filename,
        "type": get_file_type(filename),
    }

    await message.answer(
        f"✅ Fayl saqlandi!\n\n"
        f"📁 Nomi: {filename}\n\n"
        "Qanday test tayyorlaymiz?",
        reply_markup=create_quiz_keyboard()
    )


# PHOTO
@dp.message(F.photo)
async def photo_handler(message: Message):
    photo = message.photo[-1]

    file_path = UPLOAD_DIR / (
        f"{message.from_user.id}_{photo.file_unique_id}.jpg"
    )

    telegram_file = await bot.get_file(photo.file_id)

    await bot.download_file(
        telegram_file.file_path,
        destination=file_path
    )

    if file_path.exists():
        file_path.unlink()

    await message.answer(
        "🖼 Rasm yuborildi.\n"
        "Rasmdan matn o'qish (OCR) hozircha ulanmagan.\n\n"
        "PDF, DOCX, TXT yoki XLSX yuboring."
    )


# QUIZ MODE
@dp.callback_query(F.data.in_({"existing", "mixed", "new"}))
async def quiz_choice_handler(callback: CallbackQuery):
    user_id = callback.from_user.id

    if user_id not in user_files:
        await callback.answer(
            "Avval fayl yoki matn yuboring!",
            show_alert=True
        )
        return

    choices = {
        "existing": "Faqat mavjud savollar",
        "mixed": "Mavjud savollar va yangi savollar",
        "new": "Faqat yangi savollar",
    }

    user_files[user_id]["choice"] = callback.data

    await callback.answer("Tanlov qabul qilindi!")

    await callback.message.edit_text(
        f"✅ Tanlov: {choices[callback.data]}\n\n"
        "📝 Nechta savol tayyorlaymiz?",
        reply_markup=create_count_keyboard()
    )


# QUESTION COUNT
@dp.callback_query(F.data.startswith("count_"))
async def count_choice_handler(callback: CallbackQuery):
    user_id = callback.from_user.id

    if user_id not in user_files:
        await callback.answer(
            "Avval fayl yuboring!",
            show_alert=True
        )
        return

    count = int(callback.data.split("_")[1])

    user_files[user_id]["question_count"] = count

    await callback.answer("Savollar soni tanlandi!")

    await callback.message.edit_text(
        f"✅ Savollar soni: {count} ta\n"
        "AI test tayyorlashni boshlaydi."
    )

    await generate_for_user(callback.message, user_id)


# CUSTOM QUESTION COUNT
@dp.callback_query(F.data == "custom_count")
async def custom_count_handler(callback: CallbackQuery):
    user_id = callback.from_user.id

    if user_id not in user_files:
        await callback.answer(
            "Avval fayl yuboring!",
            show_alert=True
        )
        return

    awaiting_custom_count.add(user_id)

    await callback.answer()

    await callback.message.answer(
        "✏️ Savollar sonini raqam bilan yuboring.\n"
        "Masalan: 25\n\n"
        "1 dan 500 gacha son kiriting."
    )


# TEXT
# Muhim: slash bilan boshlanadigan buyruqlar matn handleriga tushmaydi.
@dp.message(F.text & ~F.text.startswith("/"))
async def text_handler(message: Message):
    user_id = message.from_user.id
    text = message.text.strip()

    if user_id in awaiting_custom_count:
        try:
            count = int(text)
        except ValueError:
            await message.answer(
                "Iltimos, faqat raqam kiriting."
            )
            return

        if not 1 <= count <= 500:
            await message.answer(
                "1 dan 500 gacha son kiriting."
            )
            return

        awaiting_custom_count.discard(user_id)

        if user_id not in user_files:
            await message.answer("Avval fayl yuboring.")
            return

        user_files[user_id]["question_count"] = count

        await generate_for_user(message, user_id)
        return

    if len(text) < 10:
        await message.answer(
            "Savollarni yoki mavzuni matn ko'rinishida yuboring."
        )
        return

    user_files[user_id] = {
        "text": text,
        "filename": "Telegram matni",
        "type": "Matn",
    }

    await message.answer(
        "📝 Matn qabul qilindi!\n\n"
        "Qanday test tayyorlaymiz?",
        reply_markup=create_quiz_keyboard()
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
            "🎉 TEST AVTOMATIK YAKUNLANDI!\\n\\n"
            f"Fan: {result['subject']}\\n"
            f"Test ID: {result['session_id']}\\n\\n"
            f"✅ To'g'ri: {result['correct_answers']}\\n"
            f"❌ Noto'g'ri: {result['incorrect_answers']}\\n"
            f"➖ Javobsiz: {result['unanswered_answers']}\\n\\n"
            f"📊 Natija: {result['score_percent']}%\\n\\n"
            "/my_results — shaxsiy natijalar\\n"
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

    await init_db()
    print("Database tayyor!")

    await seed_database()
    print("Rollar va ruxsatlar tayyor!")

    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()




if __name__ == "__main__":
    asyncio.run(main())
