import json

import time

import logging
import re
import unicodedata

from difflib import SequenceMatcher



from google import genai

from google.genai import types

from google.genai.errors import APIError

import httpx



from config import GEMINI_API_KEY



MODEL_FALLBACKS = (
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
)

MODEL = MODEL_FALLBACKS[0]
TIMEOUT_SECONDS = 45
MAX_ATTEMPTS = 2
BATCH_SIZE = 5
MAX_REGENERATION_ROUNDS = 3
RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504, 529}
STATUS_NAME_TO_CODE = {
    "DEADLINE_EXCEEDED": 504,
    "RESOURCE_EXHAUSTED": 429,
    "UNAVAILABLE": 503,
    "INTERNAL": 500,
    "BAD_GATEWAY": 502,
    "GATEWAY_TIMEOUT": 504,
    "REQUEST_TIMEOUT": 408,
}

client = genai.Client(
    api_key=GEMINI_API_KEY,
    http_options=types.HttpOptions(
        timeout=TIMEOUT_SECONDS * 1000,
        retry_options=types.HttpRetryOptions(
            attempts=1,
        ),
    ),
)


def _get_api_status_code(error: Exception) -> int | str | None:
    code = getattr(error, "code", None)
    if isinstance(code, int):
        return code
    if isinstance(code, str):
        code = code.strip().upper()
        if code.isdigit():
            return int(code)
        if code in STATUS_NAME_TO_CODE:
            return STATUS_NAME_TO_CODE[code]

    status = getattr(error, "status", None)
    if isinstance(status, int):
        return status
    if isinstance(status, str):
        status = status.strip().upper()
        if status.isdigit():
            return int(status)
        if status in STATUS_NAME_TO_CODE:
            return STATUS_NAME_TO_CODE[status]

    return code if code is not None else status


def _is_quota_error(error: Exception) -> bool:
    error_text = str(error).lower()

    quota_keywords = (
        "per day",
        "per-day",
        "daily limit",
        "requests per day",
        "free_tier_requests",
        "free tier quota",
        "quota exceeded",
        "quota_failure",
        "billing",
    )

    return any(word in error_text for word in quota_keywords)


GENERATION_JSON_SCHEMA = {
    "type": "object",
    "required": ["questions"],
    "properties": {
        "questions": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": [
                    "subject",
                    "topic",
                    "level",
                    "concept",
                    "question",
                    "options",
                    "correct_index",
                    "explanation",
                    "needs_review",
                ],
                "properties": {
                    "subject": {"type": "string"},
                    "topic": {"type": "string"},
                    "level": {"type": "string"},
                    "concept": {"type": "string"},
                    "question": {"type": "string"},
                    "options": {
                        "type": "array",
                        "minItems": 4,
                        "maxItems": 4,
                        "items": {"type": "string"},
                    },
                    "correct_index": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": 3,
                    },
                    "explanation": {"type": "string"},
                    "needs_review": {"type": "boolean"},
                },
            },
        },
    },
}

REVIEW_JSON_SCHEMA = {
    "type": "object",
    "required": ["reviews"],
    "properties": {
        "reviews": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["index", "approved", "reason"],
                "properties": {
                    "index": {"type": "integer", "minimum": 0},
                    "approved": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
            },
        },
    },
}

def _usage_token_count(metadata, field: str) -> int | None:
    value = getattr(metadata, field, None)
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def ask_ai(
    prompt: str,
    model_state: dict | None = None,
    json_schema: dict | None = None,
    usage_tracker: list | None = None,
    usage_kind: str = "unknown",
) -> str:
    last_error = None

    if model_state is None:
        model_state = {}

    preferred_model = model_state.get("preferred_model")
    ordered_models = list(MODEL_FALLBACKS)

    if preferred_model in ordered_models:
        ordered_models.remove(preferred_model)
        ordered_models.insert(0, preferred_model)

    unavailable_models = set(model_state.get("unavailable_models", []))
    ordered_models = [
        model for model in ordered_models
        if model not in unavailable_models
    ]

    for model in ordered_models:
        for attempt in range(MAX_ATTEMPTS):
            try:
                logging.info(
                    "AI so'rovi: model=%s, attempt=%s/%s",
                    model,
                    attempt + 1,
                    MAX_ATTEMPTS,
                )

                config_kwargs = {
                    "response_mime_type": "application/json",
                    "temperature": 0.2,
                }
                if json_schema is not None:
                    config_kwargs["response_json_schema"] = json_schema

                response = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=types.GenerateContentConfig(**config_kwargs),
                )

                if usage_tracker is not None:
                    metadata = getattr(response, "usage_metadata", None)
                    usage_tracker.append({
                        "model": model,
                        "usage_kind": usage_kind,
                        "prompt_token_count": _usage_token_count(
                            metadata, "prompt_token_count"
                        ),
                        "candidates_token_count": _usage_token_count(
                            metadata, "candidates_token_count"
                        ),
                        "thoughts_token_count": _usage_token_count(
                            metadata, "thoughts_token_count"
                        ),
                        "total_token_count": _usage_token_count(
                            metadata, "total_token_count"
                        ),
                    })

                response_text = response.text

                if (
                    not isinstance(response_text, str)
                    or not response_text.strip()
                ):
                    raise ValueError("AI bo'sh javob qaytardi.")

                if json_schema is not None:
                    question_rule = (
                        json_schema.get("properties", {}).get("questions")
                    )
                    if question_rule is not None:
                        payload = _parse_ai_json(response_text)
                        questions = payload.get("questions")
                        min_items = question_rule.get("minItems", 1)

                        if (
                            not isinstance(questions, list)
                            or len(questions) < min_items
                        ):
                            raise ValueError(
                                "AI bo'sh yoki yetarli bo'lmagan "
                                "questions ro'yxatini qaytardi."
                            )

                model_state["preferred_model"] = model

                logging.info(
                    "AI muvaffaqiyatli javob berdi. Model: %s",
                    model,
                )
                return response_text

            except APIError as error:
                last_error = error
                status_code = _get_api_status_code(error)
                api_status = getattr(error, "status", None)

                if status_code == 404 or (
                    status_code == 429 and _is_quota_error(error)
                ):
                    unavailable_models.add(model)
                    model_state["unavailable_models"] = list(
                        unavailable_models
                    )
                    logging.warning(
                        "%s modeli vaqtincha o'tkazib yuboriladi: %s",
                        model,
                        error,
                    )
                    break

                if status_code not in RETRYABLE_STATUS_CODES:
                    raise

                logging.warning(
                    "%s modelida API xatosi. HTTP=%s, API_STATUS=%s, attempt=%s: %s",
                    model,
                    status_code,
                    api_status,
                    attempt + 1,
                    error,
                )

            except (
                httpx.TransportError,
                TimeoutError,
                OSError,
            ) as error:
                last_error = error
                logging.warning(
                    "%s modelida ulanish/timeout xatosi: %s",
                    model,
                    error,
                )

            except ValueError as error:
                last_error = error
                logging.warning(
                    "%s modelida javob formati xatosi: %s",
                    model,
                    error,
                )
                break

            if attempt < MAX_ATTEMPTS - 1:
                wait_time = min(2 ** (attempt + 1), 20)
                logging.info(
                    "%s modelida %s soniya kutilmoqda.",
                    model,
                    wait_time,
                )
                time.sleep(wait_time)

    if last_error is None:
        raise RuntimeError("Barcha Gemini modellari o'tkazib yuborildi.")

    raise RuntimeError(
        "Barcha Gemini modellari muvaffaqiyatsiz tugadi. "
        f"Oxirgi xato: {last_error}"
    ) from last_error


def _response_shape(raw: object) -> str:
    if not isinstance(raw, str):
        return type(raw).__name__

    stripped = raw.strip()
    if not stripped:
        return "empty"
    if stripped.startswith("```"):
        return "markdown_fence"
    if stripped.startswith("{"):
        return "json_object"
    if stripped.startswith("["):
        return "json_array"
    if stripped.startswith('"'):
        return "json_string"
    return "other"


def _unwrap_markdown_fence(text: str) -> str:
    cleaned = text.strip()
    if not cleaned.startswith("```"):
        return cleaned

    lines_ = cleaned.splitlines()
    if not lines_ or not lines_[0].startswith("```"):
        return cleaned

    lines_ = lines_[1:]
    if lines_ and lines_[-1].strip() == "```":
        lines_ = lines_[:-1]

    return "\n".join(lines_).strip()


def _parse_single_embedded_object(text: str) -> dict:
    """Accept one JSON object surrounded by non-JSON prose.

    Reject arrays, multiple JSON values, and leftovers that still
    contain braces. Do not slice from the first '{' to the last '}'.
    """
    decoder = json.JSONDecoder()
    found = []
    index = 0

    while index < len(text):
        if text[index] not in "{[":
            index += 1
            continue

        try:
            value, end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            index += 1
            continue

        found.append((value, index, end))
        index = end

        if len(found) > 1:
            raise ValueError("AI javobida bir nechta JSON qiymat bor.")

    if len(found) != 1:
        raise ValueError("AI javobida aniq bitta JSON obyekt topilmadi.")

    value, start, end = found[0]
    outside = text[:start] + text[end:]
    if "{" in outside or "[" in outside:
        raise ValueError("AI javobi noaniq JSON qismlaridan iborat.")

    if not isinstance(value, dict):
        raise ValueError("AI javobi JSON obyekt bo'lishi kerak.")

    return value


def _parse_ai_json(result: str) -> dict:
    if not isinstance(result, str) or not result.strip():
        raise ValueError("AI javobi bo'sh.")

    cleaned = _unwrap_markdown_fence(result)
    if not cleaned:
        raise ValueError("AI javobi bo'sh.")

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        data = _parse_single_embedded_object(cleaned)

    if not isinstance(data, dict):
        raise ValueError("AI javobi JSON obyekt bo'lishi kerak.")

    return data


def _normalize(value: str) -> str:
    """Matnni Unicode va tinish belgilariga chidamli normallashtirish."""
    if not isinstance(value, str):
        return ""

    value = unicodedata.normalize("NFKC", value).casefold()
    result = []

    for char in value:
        if unicodedata.category(char).startswith("P"):
            result.append(" ")
        else:
            result.append(char)

    return " ".join("".join(result).split())


_DUPLICATE_STOPWORDS = {
    "va", "yoki", "ham", "uchun", "bilan", "haqida",
    "qanday", "qaysi", "nima", "necha", "nechta",
    "bu", "shu", "u", "bu", "bir", "ta",
    "dan", "ning", "ni", "ga", "da", "mi",
    "bo", "bor", "hisoblanadi",
}


def _content_tokens(value: str) -> set:
    normalized = _normalize(value)
    tokens = set(normalized.split())
    result = set()

    for token in tokens:
        if len(token) > 2 and token.endswith("i"):
            token = token[:-1]

        if len(token) > 2 and token not in _DUPLICATE_STOPWORDS:
            result.add(token)

    return result


def _token_similarity(first: set, second: set) -> tuple:
    if not first or not second:
        return 0.0, 0

    common = len(first & second)
    union = len(first | second)

    return common / union, common


def _is_duplicate(question: dict, accepted: list) -> bool:
    if not isinstance(question, dict):
        return False

    concept = _normalize(question.get("concept", ""))
    text = _normalize(question.get("question", ""))

    options = question.get("options", [])
    correct_index = question.get("correct_index")

    answer = ""
    if (
        isinstance(options, list)
        and isinstance(correct_index, int)
        and not isinstance(correct_index, bool)
        and 0 <= correct_index < len(options)
        and isinstance(options[correct_index], str)
    ):
        answer = _normalize(options[correct_index])

    concept_tokens = _content_tokens(concept)
    text_tokens = _content_tokens(text)

    for previous in accepted:
        if not isinstance(previous, dict):
            continue

        old_concept = _normalize(previous.get("concept", ""))
        old_text = _normalize(previous.get("question", ""))

        old_options = previous.get("options", [])
        old_correct_index = previous.get("correct_index")

        old_answer = ""
        if (
            isinstance(old_options, list)
            and isinstance(old_correct_index, int)
            and not isinstance(old_correct_index, bool)
            and 0 <= old_correct_index < len(old_options)
            and isinstance(old_options[old_correct_index], str)
        ):
            old_answer = _normalize(old_options[old_correct_index])

        old_concept_tokens = _content_tokens(old_concept)
        old_text_tokens = _content_tokens(old_text)

        # Bir xil javob va savol mazmunidagi kuchli kesishuv.
        if answer and old_answer and answer == old_answer:
            common_question_tokens = text_tokens & old_text_tokens
            smaller_question = min(
                len(text_tokens), len(old_text_tokens)
            )
            if (
                smaller_question >= 2
                and len(common_question_tokens) >= 2
                and len(common_question_tokens) / smaller_question >= 0.60
            ):
                return True

        if text and old_text:
            if text == old_text:
                return True

            if SequenceMatcher(None, text, old_text).ratio() >= 0.93:
                return True

            similarity, common = _token_similarity(
                text_tokens, old_text_tokens
            )

            smaller = min(len(text_tokens), len(old_text_tokens))
            if smaller >= 4 and common >= 4 and similarity >= 0.80:
                return True

            if smaller >= 4 and common / smaller >= 0.90:
                return True

        if concept and old_concept:
            if concept == old_concept:
                if answer and old_answer and answer == old_answer:
                    return True

                similarity, common = _token_similarity(
                    concept_tokens, old_concept_tokens
                )
                smaller_concept = min(
                    len(concept_tokens), len(old_concept_tokens)
                )
                if (
                    smaller_concept >= 2
                    and common >= 2
                    and similarity >= 0.80
                    and answer == old_answer
                ):
                    return True

            if (
                len(concept_tokens) >= 2
                and len(old_concept_tokens) >= 2
                and SequenceMatcher(
                    None, concept, old_concept
                ).ratio() >= 0.82
            ):
                return True

    return False

def _validate_question(item: dict) -> bool:
    reason = None

    if not isinstance(item, dict):
        reason = "savol dict emas"
    else:
        question = item.get("question")
        options = item.get("options")
        correct = item.get("correct_index")
        explanation = item.get("explanation")
        concept = item.get("concept")

        if not isinstance(question, str) or not question.strip():
            reason = "question bo'sh yoki string emas"
        elif not isinstance(concept, str) or not concept.strip():
            reason = "concept bo'sh yoki string emas"
        elif not isinstance(options, list) or len(options) != 4:
            reason = "options aynan 4 ta emas"
        elif not all(isinstance(x, str) and x.strip() for x in options):
            reason = "variantlardan biri bo'sh yoki string emas"
        elif len({_normalize(x) for x in options}) != 4:
            reason = "variantlar takrorlangan"
        elif (
            not isinstance(correct, int)
            or isinstance(correct, bool)
            or correct not in range(4)
        ):
            reason = "correct_index noto'g'ri"
        elif not isinstance(explanation, str) or not explanation.strip():
            reason = "explanation bo'sh yoki string emas"
        elif item.get("needs_review") is not False:
            if "needs_review" not in item:
                review_state = "missing"
            elif item.get("needs_review") is None:
                review_state = "null"
            elif item.get("needs_review") is True:
                review_state = "true"
            else:
                review_state = type(item.get("needs_review")).__name__
            reason = f"needs_review false emas ({review_state})"

    if reason:
        logging.warning("Savol validatsiyadan o'tmadi: %s", reason)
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
            "Faqat manbada aniq mavjud bo'lgan savollarni ajrat. "
            "Yangi savol, fakt yoki javob yaratma."
        ),
        "mixed": (
            "Manbadagi mavjud savollardan foydalan va shu mavzuga "
            "oid ishonchli bilimlarga asoslangan yangi savollar ham yarat."
        ),
        "new": (
            "Manbani mavzu ko'rsatmasi sifatida qabul qil. Shu mavzu "
            "bo'yicha ishonchli umumiy bilimlardan yangi savollar yarat."
        ),
    }

    grounding_instructions = {
        "existing": (
            "Har bir to'g'ri javob manbada aniq tasdiqlansin. "
            "Manbada yo'q faktni qo'shma. Ma'lumot yetarli bo'lmasa, "
            "savol yaratma."
        ),
        "mixed": (
            "Mavjud savollar manbaga mos bo'lsin. Yangi savollar "
            "mavzuga oid ishonchli bilimlarga asoslanishi mumkin."
        ),
        "new": (
            "Manba yagona fakt manbasi emas. Mavzuga oid ishonchli "
            "umumiy bilimlardan foydalanish mumkin. Manbada aynan "
            "yozilmagan to'g'ri faktlarni faqat shu mavzu doirasida qo'lla."
        ),
    }

    if mode not in mode_instructions:
        raise ValueError(f"Noto'g'ri generation mode: {mode}")

    previous = json.dumps(previous_questions[-20:], ensure_ascii=False)

    task = (
        f"{count} ta savol yarat."
        if mode == "existing"
        else f"{count} ta yangi, noyob savol yarat."
    )

    return f"""Sen NEXUS Quiz professional test yaratuvchisisan.

VAZIFA:
{task}

REJIM:
{mode_instructions[mode]}

FAKTIK ASOS:
{grounding_instructions[mode]}

SIFAT TALABLARI:
1. Har savolda aynan 4 ta turli variant bo'lsin.
2. Faqat bitta javob to'g'ri bo'lsin.
3. Savollar o'zbek tilida yozilsin.
4. Har savol alohida bilim nuqtasini tekshirsin.
5. Bir faktni boshqa so'zlar bilan qayta so'rash ham takror hisoblanadi.
6. Bir xil ta'rif, xususiyat, vazifa yoki natijani ikki marta tekshirma.
7. Tanlangan rejimning faktik asos talablariga rioya qil.
8. Noto'g'ri variantlar savol mavzusiga mantiqan mos bo'lsin.
9. needs_review faqat JSON boolean false bo'lsin.
10. Savol haqiqiy bilimni tekshirsin, matndan so'z yoki atama topishni emas.
11. Tinish belgisi, imlo yoki so'z tartibi haqida savol yaratma.
12. Savollar tushuncha, ta'rif, vazifa, xususiyat yoki jarayonni tekshirsin.
13. Har bir savol uchun avval tekshiriladigan bilim nuqtasini aniqlab ol.
14. OLDINGI SAVOLLAR bilan bir xil bilim nuqtasini tekshiradigan savolni yaratma.
15. Oldingi savolning javobi bilan bir xil faktni boshqa shaklda so'rama.
16. Savollar sonini to'ldirish uchun sifatni pasaytirma.
17. Izoh qisqa va aniq bo'lsin.
18. Faqat JSON obyekt qaytar. Markdown yozma.

OLDINGI SAVOLLAR:
Bularni takrorlama:
{previous}

PARTIYA: {batch_number}

JSON SHAKLI:
{{
  "questions": [
    {{
      "subject": "Biologiya",
      "topic": "Hujayra",
      "level": "fundamental",
      "concept": "Hujayra tuzilishi",
      "question": "Savol matni?",
      "options": ["A", "B", "C", "D"],
      "correct_index": 0,
      "explanation": "Qisqa izoh.",
      "needs_review": false
    }}
  ]
}}

MANBA / MAVZU:
{source_text}
"""


def _review_questions(
    source_text: str,
    questions: list,
    model_state: dict | None = None,
    mode: str = "existing",
    usage_tracker: list | None = None,
) -> list:

    review_scope = {
        "existing": "Har bir javob manbada aniq tasdiqlanishi shart.",
        "mixed": "Savollar manbaga yoki mavzuga oid ishonchli bilimlarga asoslanishi mumkin.",
        "new": "Manba mavzu ko'rsatmasidir. Mavzuga oid ishonchli umumiy bilimlarni ham qabul qil. To'g'ri savolni faqat manbada aynan yozilmagani uchun rad etma.",
    }[mode]

    if not questions:

        return []



    prompt = f"""

Sen NEXUS Quiz uchun qat'iy ilmiy tekshiruvchisan.

TEKSHIRUV REJIMI:
{review_scope}



Har bir savolni alohida tekshir:

- To'g'ri javob haqiqatan to'g'rimi?

- Boshqa variant ham to'g'ri bo'lishi mumkinmi?

- Savol manbaga mosmi?

- Izoh javobni asoslaydimi?

- Savol tushunarlimi va aniqmi?
- Savol haqiqiy bilim yoki tushunchani tekshiradimi?
- Savol faqat so'z, atama yoki tinish belgisini topishni so'rayaptimi?
- Savol boshqa savol bilan bir xil bilim nuqtasini tekshiryaptimi?
- Noto'g'ri variantlar mavzuga mazmunan mosmi?
- Ta'limiy qiymati bo'lmagan savol uchun approved=false qaytar.




FAKTIK SIFAT ? ENG MUHIM MEZON:
1. To'g'ri javob faktik jihatdan to'g'ri ekanini tekshir.
2. Bir nechta variant to'g'ri bo'lishi mumkin bo'lsa approved=false.
3. Savol yoki javob noto'g'ri faktga asoslansa approved=false.
4. Noto'g'ri variantlar savol mazmuniga mos bo'lsin.
5. Savol aniq, tushunarli va ta'limiy qiymatga ega bo'lsin.
6. Tekshiruv rejimi talablariga rioya qil.
7. Shubhali yoki ishonchli tasdiqlab bo'lmaydigan faktni tasdiqlama.

Har bir savol uchun aynan bitta review yoz.

Indexlar kiruvchi savollar tartibiga mos bo'lsin.

Savollarni tashlab ketma va yangi index yaratma.

Ko'rib chiqilmagan savolni approved=true qilib bo'lmaydi.



Javob shakli:

- Yuqori daraja JSON massiv, satr yoki null bo'lmasin.

- Faqat bitta JSON obyekt qaytar. Markdown va izoh yozma.

- Obyekt kaliti reviews bo'lsin.

- index JSON butun soni, approved JSON boolean, reason bo'sh bo'lmagan satr bo'lsin.

- approved qiymatini "true" yoki "false" satr sifatida yozma.



Manba:

{source_text}



Savollar:

{json.dumps(questions, ensure_ascii=False)}



Faqat shu JSON obyekt:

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



    last_error = None

    for review_attempt in range(3):
        retry_prompt = prompt
        raw_response = None

        if review_attempt > 0:
            retry_prompt += (
                "\n\nOldingi javob yaroqsiz edi. "
                "Faqat bitta JSON obyekt qaytar. "
                "Yuqori daraja massiv, satr yoki null bo'lmasin. "
                "Kalit nomi reviews bo'lsin. "
                "Har bir savol indeksi aynan bir marta kelsin. "
                "approved faqat JSON boolean true yoki false bo'lsin."
            )

        try:
            raw_response = ask_ai(
                retry_prompt,
                model_state=model_state,
                json_schema=REVIEW_JSON_SCHEMA,
                usage_tracker=usage_tracker,
                usage_kind="review",
            )
            data = _parse_ai_json(raw_response)
            reviews = data.get("reviews")

            if (
                not isinstance(reviews, list)
                or len(reviews) != len(questions)
            ):
                raise RuntimeError(
                    "AI tekshiruvi barcha savollar uchun "
                    "to'liq natija bermadi."
                )

            indexed = {}

            for review in reviews:
                if not isinstance(review, dict):
                    raise RuntimeError("AI review formati noto'g'ri.")

                index = review.get("index")
                approved = review.get("approved")
                reason_text = review.get("reason")

                if (
                    not isinstance(index, int)
                    or isinstance(index, bool)
                    or index not in range(len(questions))
                ):
                    raise RuntimeError(
                        "AI review indexlari savollar oralig'ida emas."
                    )

                if index in indexed:
                    raise RuntimeError("AI review indeksi takrorlandi.")

                if not isinstance(approved, bool):
                    raise RuntimeError(
                        "AI review approved JSON boolean emas."
                    )

                if not isinstance(reason_text, str) or not reason_text.strip():
                    raise RuntimeError("AI review reason satri yo'q.")

                indexed[index] = review

            if set(indexed) != set(range(len(questions))):
                raise RuntimeError(
                    "AI review ko'rib chiqilmagan savolni qoldirdi."
                )

            logging.info(
                "AI review muvaffaqiyatli: %s ta savol, urinish %s/3.",
                len(questions),
                review_attempt + 1,
            )

            return [indexed[i] for i in range(len(questions))]

        except (ValueError, RuntimeError) as error:
            last_error = error
            logging.warning(
                "AI review formati xatosi: urinish %s/3: %s | "
                "javob_uzunligi=%s | javob_shakli=%s",
                review_attempt + 1,
                error,
                len(raw_response) if isinstance(raw_response, str) else None,
                _response_shape(raw_response),
            )

    raise RuntimeError(
        "AI review 3 urinishda ham to'g'ri formatda kelmadi. "
        f"Oxirgi xato: {last_error}"
    ) from last_error

def generate_quiz(
    source_text: str,
    mode: str,
    count: int,
    usage_tracker: list | None = None,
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

    model_state = {}
    accepted = []
    rejected = []
    batch_number = 0

    max_batches = count + MAX_REGENERATION_ROUNDS
    consecutive_no_progress = 0

    while (
        len(accepted) < count
        and batch_number < max_batches
        and consecutive_no_progress < MAX_REGENERATION_ROUNDS
    ):
        batch_number += 1
        accepted_before_batch = len(accepted)
        remaining = count - len(accepted)
        batch_count = min(BATCH_SIZE, remaining)
        previous = accepted + rejected[-20:]

        prompt = _build_generation_prompt(
            source_text=source_text,
            mode=mode,
            count=batch_count,
            previous_questions=previous,
            batch_number=batch_number,
        )

        logging.info(
            "AI partiya %s/%s: %s ta savol so'ralmoqda.",
            batch_number, max_batches, batch_count,
        )

        raw = ask_ai(
            prompt,
            model_state=model_state,
            json_schema=GENERATION_JSON_SCHEMA,
            usage_tracker=usage_tracker,
            usage_kind="generation",
        )

        try:
            data = _parse_ai_json(raw)
        except (ValueError, TypeError) as error:
            consecutive_no_progress += 1
            logging.warning(
                "AI JSON xatosi. Batch=%s, xato=%s, "
                "ketma-ket_muvaffaqiyatsiz=%s",
                batch_number, error, consecutive_no_progress,
            )
            continue

        questions = data.get("questions", [])

        logging.info(
            "AI JSON diagnostika: keys=%s, questions_type=%s, questions_count=%s",
            list(data.keys()),
            type(questions).__name__,
            len(questions) if isinstance(questions, list) else "N/A",
        )

        if not isinstance(questions, list):
            consecutive_no_progress += 1
            logging.warning(
                "AI questions ro'yxatini qaytarmadi. "
                "Ketma-ket muvaffaqiyatsiz: %s",
                consecutive_no_progress,
            )
            continue

        candidates = []

        for item in questions:
            if not _validate_question(item):
                if isinstance(item, dict):
                    rejected.append(item)
                continue

            if _is_duplicate(item, accepted + candidates):
                rejected.append(item)
                continue

            candidates.append(item)

            if len(candidates) >= remaining:
                break

        if not candidates:
            logging.warning(
                "Partiya %s da yaroqli savol topilmadi.",
                batch_number,
            )
            rejected = rejected[-50:]
            consecutive_no_progress += 1
            continue

        reviews = _review_questions(
            source_text,
            candidates,
            model_state=model_state,
            mode=mode,
            usage_tracker=usage_tracker,
        )

        for index, item in enumerate(candidates):
            if len(accepted) >= count:
                break

            if reviews[index]["approved"] is True:
                accepted.append(item)
            else:
                rejected.append(item)
                logging.warning(
                    "AI savoli rad etildi: concept=%s, review=%s",
                    item.get("concept", "N/A"),
                    str(reviews[index].get("reason", "Sabab ko'rsatilmagan"))[:300],
                )

        rejected = rejected[-50:]

        if len(accepted) == accepted_before_batch:
            consecutive_no_progress += 1
        else:
            consecutive_no_progress = 0

        logging.info(
            "AI holati: %s/%s savol tasdiqlandi.",
            len(accepted), count,
        )

    if len(accepted) != count:
        raise RuntimeError(
            "Sifat talabiga javob beradigan savollar yetarli emas. "
            f"So'ralgan: {count}, tasdiqlangan: {len(accepted)}. "
            f"Urinishlar: {batch_number}/{max_batches}. "
            "Qisman test yuborilmadi."
        )

    return accepted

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
