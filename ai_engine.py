import json
import time
import logging
from difflib import SequenceMatcher

from google import genai
from google.genai import types
from google.genai.errors import APIError
import httpx2

from config import GEMINI_API_KEY


MODEL = "gemini-3.5-flash"
TIMEOUT_SECONDS = 90
MAX_ATTEMPTS = 3
BATCH_SIZE = 5
MAX_REGENERATION_ROUNDS = 3

client = genai.Client(
    api_key=GEMINI_API_KEY,
    http_options=types.HttpOptions(
        timeout=TIMEOUT_SECONDS * 1000,
        retry_options=types.HttpRetryOptions(
            attempts=1,
        ),
    ),
)

def ask_ai(prompt: str) -> str:
    last_error = None

    retryable_statuses = {
        408, 500, 502, 503, 504, 529
    }

    for attempt in range(MAX_ATTEMPTS):
        try:
            response = client.models.generate_content(
                model=MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )

            if not response.text:
                raise ValueError("AI bo'sh javob qaytardi.")

            return response.text

        except APIError as error:
            status = getattr(error, "status", None)

            if status == 429:
                raise RuntimeError(
                    "Gemini API kvotasi yoki tezlik limiti tugagan. "
                    "Qayta urinishdan oldin limit tiklanishini kuting. "
                    f"Asl xato: {error}"
                ) from error

            if status not in retryable_statuses:
                raise

            last_error = error

        except (httpx2.TransportError, TimeoutError, OSError) as error:
            last_error = error

        if attempt < MAX_ATTEMPTS - 1:
            wait_time = 2 ** (attempt + 1)

            logging.warning(
                "Gemini vaqtinchalik xatosi. "
                "Urinish %s/%s. %s soniya kutiladi. Xato: %s",
                attempt + 1,
                MAX_ATTEMPTS,
                wait_time,
                last_error,
            )

            time.sleep(wait_time)

    raise RuntimeError(
        f"Gemini API {MAX_ATTEMPTS} urinishdan keyin javob bermadi: "
        f"{last_error}"
    ) from last_error



def _parse_ai_json(result: str) -> dict:
    cleaned = result.strip()

    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")

        if start < 0 or end <= start:
            raise ValueError("AI javobida JSON topilmadi.")

        data = json.loads(cleaned[start:end + 1])

    if not isinstance(data, dict):
        raise ValueError("AI javobi JSON obyekt bo'lishi kerak.")

    return data


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def _is_duplicate(question: dict, accepted: list) -> bool:
    concept = _normalize(question.get("concept", ""))
    text = _normalize(question.get("question", ""))

    for previous in accepted:
        old_concept = _normalize(previous.get("concept", ""))
        old_text = _normalize(previous.get("question", ""))

        if concept and old_concept:
            if SequenceMatcher(None, concept, old_concept).ratio() >= 0.82:
                return True

        if text and old_text:
            if SequenceMatcher(None, text, old_text).ratio() >= 0.90:
                return True

    return False


def _validate_question(item: dict) -> bool:
    if not isinstance(item, dict):
        return False

    question = item.get("question")
    options = item.get("options")
    correct = item.get("correct_index")
    explanation = item.get("explanation")
    concept = item.get("concept")

    if not isinstance(question, str) or not question.strip():
        return False

    if not isinstance(concept, str) or not concept.strip():
        return False

    if not isinstance(options, list) or len(options) != 4:
        return False

    if not all(isinstance(x, str) and x.strip() for x in options):
        return False

    if len({_normalize(x) for x in options}) != 4:
        return False

    if (
        not isinstance(correct, int)
        or isinstance(correct, bool)
        or correct not in range(4)
    ):
        return False

    if not isinstance(explanation, str) or not explanation.strip():
        return False

    if item.get("needs_review") is not False:
        return False

    return True


def _build_generation_prompt(
    source_text: str,
    mode: str,
    count: int,
    previous_questions: list,
    batch_number: int,
) -> str:

    mode_instructions = {
        "existing": (
            "Faqat manbadagi mavjud savollarni ajrat. "
            "Yangi savol yoki yangi fakt yaratma."
        ),
        "mixed": (
            "Mavjud savollarni ishlat va manbadagi bilimlarga "
            "asoslangan yangi savollar ham yarat."
        ),
        "new": (
            "Manba mavzulari asosida yangi savollar yarat. "
            "Manbadan tashqaridagi ishonchsiz faktlardan foydalanma."
        ),
    }

    previous = json.dumps(
        previous_questions,
        ensure_ascii=False,
    )

    return f"""
Sen NEXUS Quiz professional test yaratuvchisisan.

MANBA TAHLILI:
Fan, asosiy mavzu, kichik mavzular va tushunchalarni aniqlagin.

VAZIFA:
{count} ta yangi, noyob test savoli yarat.

REJIM:
{mode_instructions[mode]}

SAVOL DARAJALARI:
- Taxminan 30% fundamental.
- Taxminan 40% yondosh.
- Taxminan 30% chuqur.
- Savollar darajasi manba murakkabligiga mos bo'lsin.

QOIDALAR:
1. Har savolda aynan 4 ta variant bo'lsin.
2. Faqat bitta to'g'ri javob bo'lsin.
3. O'zbek tilida yoz.
4. Savollar bir-birini takrorlamasin.
5. Har savol alohida bilim nuqtasini tekshirsin.
6. Matematik hisob va formulalarni tekshir.
7. Sana va ilmiy faktlarni taxmin qilma.
8. Ishonchsiz savol uchun needs_review=true yoz.
9. Izoh qisqa va mazmunli bo'lsin.
10. JSON tashqarisida matn yozma.

Oldingi yaratilgan savollar — ularni takrorlama:
{previous}

Partiya raqami: {batch_number}

FAQAT SHU JSON FORMAT:
{{
  "questions": [
    {{
      "subject": "Biologiya",
      "topic": "Hujayra",
      "level": "fundamental",
      "concept": "Hujayra membranasi",
      "question": "Savol matni?",
      "options": [
        "Birinchi variant",
        "Ikkinchi variant",
        "Uchinchi variant",
        "To'rtinchi variant"
      ],
      "correct_index": 0,
      "explanation": "Javob izohi.",
      "needs_review": false
    }}
  ]
}}

MANBA:
{source_text}
"""


def _review_questions(source_text: str, questions: list) -> list:
    if not questions:
        return []

    prompt = f"""
Sen NEXUS Quiz uchun qat'iy ilmiy tekshiruvchisan.

Har bir savolni alohida tekshir:
- To'g'ri javob haqiqatan to'g'rimi?
- Boshqa variant ham to'g'ri bo'lishi mumkinmi?
- Savol manbaga mosmi?
- Izoh javobni asoslaydimi?
- Savol tushunarlimi va aniqmi?

Manbada tasdiqlanmagan yoki noaniq savolni qabul qilma.
Har bir savol uchun aynan bitta review yoz.
Indexlar kiruvchi savollar tartibiga mos bo'lsin.
Savollarni tashlab ketma va yangi index yaratma.

Manba:
{source_text}

Savollar:
{json.dumps(questions, ensure_ascii=False)}

Faqat quyidagi JSON format:
{{
  "reviews": [
    {{
      "index": 0,
      "approved": true,
      "reason": "Qisqa izoh"
    }}
  ]
}}
"""

    data = _parse_ai_json(ask_ai(prompt))
    reviews = data.get("reviews")

    if not isinstance(reviews, list) or len(reviews) != len(questions):
        raise RuntimeError(
            "AI tekshiruvi barcha savollar uchun to'liq natija bermadi."
        )

    indexed = {}

    for review in reviews:
        if not isinstance(review, dict):
            raise RuntimeError("AI review formati noto'g'ri.")

        index = review.get("index")

        if (
            not isinstance(index, int)
            or isinstance(index, bool)
            or index not in range(len(questions))
            or index in indexed
            or not isinstance(review.get("approved"), bool)
        ):
            raise RuntimeError("AI review indexlari yoki natijalari noto'g'ri.")

        indexed[index] = review

    if len(indexed) != len(questions):
        raise RuntimeError("AI review natijalari to'liq emas.")

    return [indexed[i] for i in range(len(questions))]



def generate_quiz(
    source_text: str,
    mode: str,
    count: int,
):
    if mode not in ("existing", "mixed", "new"):
        raise ValueError("Noto'g'ri test rejimi.")

    if (
        not isinstance(count, int)
        or isinstance(count, bool)
        or not 1 <= count <= 500
    ):
        raise ValueError("Savollar soni 1 dan 500 gacha bo'lishi kerak.")

    if not isinstance(source_text, str) or not source_text.strip():
        raise ValueError("Manba matni bo'sh.")

    accepted = []
    rejected = []
    batch_number = 0

    max_batches = (
        (count + BATCH_SIZE - 1) // BATCH_SIZE
        + MAX_REGENERATION_ROUNDS
    )

    while len(accepted) < count and batch_number < max_batches:
        batch_number += 1

        remaining = count - len(accepted)
        batch_count = min(BATCH_SIZE, remaining)

        previous = accepted + rejected

        prompt = _build_generation_prompt(
            source_text=source_text,
            mode=mode,
            count=batch_count,
            previous_questions=previous,
            batch_number=batch_number,
        )

        logging.info(
            "AI partiya %s/%s: %s ta savol so'ralmoqda.",
            batch_number,
            max_batches,
            batch_count,
        )

        # API xatosida davom etmaymiz: keraksiz so'rovlar yuborilmaydi.
        raw = ask_ai(prompt)

        try:
            data = _parse_ai_json(raw)
        except (ValueError, TypeError):
            logging.exception("AI JSON formati noto'g'ri.")
            continue

        questions = data.get("questions", [])

        if not isinstance(questions, list):
            logging.warning("AI questions ro'yxatini qaytarmadi.")
            continue

        candidates = []

        for item in questions:
            if not _validate_question(item):
                if isinstance(item, dict):
                    rejected.append(item)
                continue

            comparison_pool = accepted + candidates + rejected

            if _is_duplicate(item, comparison_pool):
                rejected.append(item)
                continue

            candidates.append(item)

        if not candidates:
            logging.warning(
                "Partiya %s da sifat talabiga mos savol topilmadi.",
                batch_number,
            )
            continue

        # Review API xatosi bo'lsa, xato yuqoriga uzatiladi.
        reviews = _review_questions(source_text, candidates)

        for index, item in enumerate(candidates):
            review = reviews[index]

            if review["approved"] is True:
                accepted.append(item)
            else:
                rejected.append(item)

        logging.info(
            "AI holati: %s/%s savol tasdiqlandi.",
            len(accepted),
            count,
        )

    if len(accepted) != count:
        raise RuntimeError(
            "Sifat talabiga javob beradigan savollar yetarli emas. "
            f"So'ralgan: {count}, tasdiqlangan: {len(accepted)}. "
            "Qisman test yuborilmadi."
        )

    return accepted[:count]


if __name__ == "__main__":
    result = generate_quiz(
        source_text=(
            "Biologiya: Hujayra tirik organizmlarning "
            "tuzilish va funksional birligidir."
        ),
        mode="new",
        count=2,
    )

    print(json.dumps(result, ensure_ascii=False, indent=2))


