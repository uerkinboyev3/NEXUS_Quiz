
import json
import os
import time
import re
from difflib import SequenceMatcher

from google import genai
from google.genai import types

from config import GEMINI_API_KEY


# ============================================================
# 1. SOZLAMALAR
# ============================================================

MODEL = "gemini-3.5-flash-lite"

OUTPUT_FILE = "test_10_questions_result.json"
TEMP_FILE = OUTPUT_FILE + ".tmp"

MAX_ATTEMPTS = 3
BATCH_SIZE = 5
TOTAL_QUESTIONS = 10

client = genai.Client(api_key=GEMINI_API_KEY)


# ============================================================
# 2. BATCHLAR
# ============================================================

batches = [
    {
        "name": "1-so'rov",
        "distribution": {
            "basic": 2,
            "adjacent": 2,
            "advanced": 1
        }
    },
    {
        "name": "2-so'rov",
        "distribution": {
            "basic": 1,
            "adjacent": 2,
            "advanced": 2
        }
    }
]

LEVELS = {
    "basic",
    "adjacent",
    "intermediate",
    "advanced"
}


# ============================================================
# 3. MATNNI NORMALIZATSIYA QILISH
# ============================================================

def normalize(text):

    if not isinstance(text, str):
        return ""

    text = text.casefold().strip()
    text = re.sub(r"[^\w\s]", "", text)

    return " ".join(text.split())


# ============================================================
# 4. MATNIY TAKRORLANISHNI TEKSHIRISH
# ============================================================

def is_text_similar(question, existing_questions):

    current = normalize(question)

    for old in existing_questions:

        previous = normalize(old)

        if not current or not previous:
            continue

        if current == previous:
            return True

        similarity = SequenceMatcher(
            None,
            current,
            previous
        ).ratio()

        if similarity >= 0.90:
            return True

    return False


# ============================================================
# 5. JSON NATIJASINI XAVFSIZ SAQLASH
# ============================================================

def save_results(questions):

    with open(
        TEMP_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            questions,
            file,
            ensure_ascii=False,
            indent=2
        )

        file.flush()
        os.fsync(file.fileno())

    os.replace(
        TEMP_FILE,
        OUTPUT_FILE
    )


# ============================================================
# 6. OLDINGI NATIJANI YUKLASH
# ============================================================

def load_existing_results():

    if not os.path.exists(OUTPUT_FILE):

        print("Oldingi natija fayli topilmadi.")
        print("Yangi test boshlanadi.")

        return []

    try:

        with open(
            OUTPUT_FILE,
            "r",
            encoding="utf-8"
        ) as file:

            questions = json.load(file)

    except (json.JSONDecodeError, OSError) as error:

        raise RuntimeError(
            f"Natija faylini o'qib bo'lmadi: {error}"
        ) from error

    if not isinstance(questions, list):

        raise ValueError(
            "Natija faylining asosiy tarkibi ro'yxat emas."
        )

    if len(questions) not in (0, 5, 10):

        raise ValueError(
            f"Faylda {len(questions)} ta savol bor. "
            "Davom ettirish uchun 0, 5 yoki 10 ta savol "
            "bo'lishi kerak. Fayl o'zgartirilmadi."
        )

    # Mavjud savollar tuzilishini tekshirish
    for index, question in enumerate(questions, 1):

        if not isinstance(question, dict):

            raise ValueError(
                f"{index}-mavjud savol obyekt emas."
            )

        required = [
            "level",
            "question",
            "options",
            "correct_index",
            "explanation"
        ]

        for key in required:

            if key not in question:

                raise ValueError(
                    f"{index}-mavjud savolda {key} maydoni yo'q."
                )

        if not isinstance(question["question"], str):

            raise ValueError(
                f"{index}-mavjud savol matni noto'g'ri."
            )

        if not isinstance(question["options"], list):

            raise ValueError(
                f"{index}-mavjud savol variantlari noto'g'ri."
            )

        if len(question["options"]) != 4:

            raise ValueError(
                f"{index}-mavjud savolda 4 ta variant yo'q."
            )

        correct = question["correct_index"]

        if (
            not isinstance(correct, int)
            or isinstance(correct, bool)
            or correct not in range(4)
        ):

            raise ValueError(
                f"{index}-mavjud savol javob indeksi noto'g'ri."
            )

    print(
        f"Mavjud natija yuklandi: {len(questions)} ta savol."
    )

    return questions


# ============================================================
# 7. TEXNIK VALIDATSIYA
# ============================================================

def validate_questions(
    questions,
    existing_questions,
    expected_distribution
):

    errors = []

    if not isinstance(questions, list):

        return ["questions ro'yxat shaklida emas."]

    if len(questions) != BATCH_SIZE:

        return [
            f"Aynan {BATCH_SIZE} ta savol kerak, "
            f"ammo {len(questions)} ta keldi."
        ]

    valid_questions = []

    level_counts = {
        "basic": 0,
        "adjacent": 0,
        "intermediate": 0,
        "advanced": 0
    }

    existing_texts = [
        item["question"]
        for item in existing_questions
    ]

    for index, question in enumerate(questions, 1):

        if not isinstance(question, dict):

            errors.append(
                f"{index}-savol obyekt emas."
            )
            continue

        required = [
            "level",
            "question",
            "options",
            "correct_index",
            "explanation"
        ]

        missing = [
            key for key in required
            if key not in question
        ]

        if missing:

            errors.append(
                f"{index}-savolda maydonlar yo'q: {missing}"
            )
            continue

        level = question["level"]
        text = question["question"]
        options = question["options"]
        correct = question["correct_index"]
        explanation = question["explanation"]

        # Daraja
        if not isinstance(level, str) or level not in LEVELS:

            errors.append(
                f"{index}-savolda level noto'g'ri: {level}"
            )

        else:

            level_counts[level] += 1

        # Savol matni
        if not isinstance(text, str) or not text.strip():

            errors.append(
                f"{index}-savol matni bo'sh."
            )
            continue

        # Izoh
        if (
            not isinstance(explanation, str)
            or not explanation.strip()
        ):

            errors.append(
                f"{index}-savol izohi bo'sh."
            )

        # Variantlar
        if not isinstance(options, list) or len(options) != 4:

            errors.append(
                f"{index}-savolda aynan 4 ta variant kerak."
            )
            continue

        if not all(
            isinstance(option, str) and option.strip()
            for option in options
        ):

            errors.append(
                f"{index}-savolda bo'sh variant mavjud."
            )
            continue

        normalized_options = [
            normalize(option)
            for option in options
        ]

        if len(set(normalized_options)) != 4:

            errors.append(
                f"{index}-savolda takroriy variantlar bor."
            )

        # Javob indeksi
        if (
            not isinstance(correct, int)
            or isinstance(correct, bool)
            or correct not in range(4)
        ):

            errors.append(
                f"{index}-savolda correct_index noto'g'ri."
            )

        # Takroriy savol
        previous_texts = (
            existing_texts
            + [
                item["question"]
                for item in valid_questions
            ]
        )

        if is_text_similar(text, previous_texts):

            errors.append(
                f"{index}-savol matni takrorlangan: {text}"
            )

        valid_questions.append(question)

    # Darajalar taqsimoti
    for level, expected in expected_distribution.items():

        actual = level_counts[level]

        if actual != expected:

            errors.append(
                f"{level}: {expected} ta kerak, "
                f"{actual} ta yaratildi."
            )

    if level_counts["intermediate"] != 0:

        errors.append(
            "Intermediate darajali savol kutilmagan."
        )

    return errors


# ============================================================
# 8. AI EKSPERT TEKSHIRUVI
# ============================================================

def review_questions(
    new_questions,
    existing_questions
):

    prompt = f"""
Sen biologiya fanidan professional testlar ekspertisan.

AVVALGI SAVOLLAR:

{json.dumps(existing_questions, ensure_ascii=False)}


YANGI SAVOLLAR:

{json.dumps(new_questions, ensure_ascii=False)}


Har bir yangi savolni tekshir:

1. Avvalgi savollar bilan mazmunan takrorlanganmi?
2. To'g'ri javob biologik jihatdan to'g'rimi?
3. correct_index haqiqiy javobni ko'rsatyaptimi?
4. Izoh javobni to'g'ri tushuntiradimi?
5. Ilmiy yoki anatomik xato bormi?
6. Savol noaniqmi?
7. Bir nechta javob to'g'ri bo'lishi mumkinmi?
8. Savol mustaqil bilimni tekshiradimi?
9. Variantlar bir-birini takrorlayaptimi?
10. Savolda javobni oshkor qiluvchi belgi bormi?

Mazmuniy takrorlanishni alohida tekshir.
Faqat so'zlar farqli bo'lishi yetarli emas.

Taxminiy e'tirozlarni xato deb belgilama.
Manbada tasdiqlanmagan raqamlarni to'g'ri deb taxmin qilma.

Barcha savollar tekshiruvdan o'tgandagina approved=true bo'lsin.

Faqat JSON qaytar:

{{
    "approved": true,
    "issues": []
}}

Muammo bo'lsa:

{{
    "approved": false,
    "issues": [
        "1-savol: avvalgi savol bilan mazmunan takror."
    ]
}}

Boshqa matn yozma.
"""

    response = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1
        )
    )

    if not response.text:

        raise ValueError(
            "Ekspert AI bo'sh javob qaytardi."
        )

    try:

        result = json.loads(response.text)

    except json.JSONDecodeError as error:

        raise ValueError(
            "Ekspert javobi noto'g'ri JSON."
        ) from error

    if not isinstance(result, dict):

        raise ValueError(
            "Ekspert javobi obyekt emas."
        )

    approved = result.get("approved")
    issues = result.get("issues")

    if not isinstance(approved, bool):

        raise ValueError(
            "Ekspert approved qiymatini bermadi."
        )

    if not isinstance(issues, list):

        raise ValueError(
            "Ekspert issues ro'yxatini bermadi."
        )

    if not all(
        isinstance(issue, str) and issue.strip()
        for issue in issues
    ):

        raise ValueError(
            "Ekspert issues ichida noto'g'ri element bor."
        )

    if approved and issues:

        raise ValueError(
            "Ziddiyatli ekspert javobi: "
            "approved=true, ammo issues mavjud."
        )

    if not approved and not issues:

        raise ValueError(
            "approved=false, ammo muammolar ko'rsatilmagan."
        )

    return result


# ============================================================
# 9. BIR BATCHNI YARATISH
# ============================================================

def generate_batch(batch, all_questions):

    distribution = batch["distribution"]

    previous_questions = [
        item["question"]
        for item in all_questions
    ]

    prompt = f"""
Sen professional biologiya testlari tuzuvchisisan.

MAVZU:
Katta qon aylanish doirasi.

ASOSIY MA'LUMOT:
Katta qon aylanish doirasi chap qorinchadan boshlanib,
aorta orqali tana to'qimalariga boradi va kovak venalar
orqali o'ng bo'lmachada yakunlanadi.

AVVALGI SAVOLLAR:
{json.dumps(previous_questions, ensure_ascii=False)}

Aynan 5 ta yangi va mustaqil savol yarat.

DARAJALAR TAQSIMOTI:
basic: {distribution["basic"]} ta
adjacent: {distribution["adjacent"]} ta
advanced: {distribution["advanced"]} ta

TALABLAR:

1. Avvalgi savollarni takrorlama.
2. Bir xil biologik bilimni boshqa jumla bilan qayta so'rama.
3. Har bir savol alohida bilimni tekshirsin.
4. Faqat ishonchli biologik faktlardan foydalan.
5. Manbada bo'lmagan raqamlarni taxmin qilma.
6. Har bir savolda 4 ta turli variant bo'lsin.
7. Faqat bitta javob to'g'ri bo'lsin.
8. correct_index 0 dan 3 gacha bo'lsin.
9. Izoh ilmiy va grammatik jihatdan to'g'ri bo'lsin.
10. Faqat basic, adjacent va advanced darajalaridan foydalan.
11. Darajalar taqsimotiga qat'iy rioya qil.

Faqat JSON qaytar:

{{
    "questions": [
        {{
            "level": "basic",
            "question": "Savol",
            "options": ["A", "B", "C", "D"],
            "correct_index": 0,
            "explanation": "Izoh"
        }}
    ]
}}

Boshqa matn yozma.
"""

    response = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.2
        )
    )

    if not response.text:

        raise ValueError(
            "AI bo'sh javob qaytardi."
        )

    try:

        data = json.loads(response.text)

    except json.JSONDecodeError as error:

        raise ValueError(
            "AI javobi noto'g'ri JSON."
        ) from error

    if not isinstance(data, dict):

        raise ValueError(
            "AI JSON javobining asosiy obyekti noto'g'ri."
        )

    return data.get("questions")


# ============================================================
# 10. ASOSIY JARAYON
# ============================================================

def main():

    print("\n========== NEXUS QUIZ TEST ==========")

    print(f"Model: {MODEL}")

    # Mavjud natijani yuklash
    all_questions = load_existing_results()

    current_count = len(all_questions)

    if current_count == TOTAL_QUESTIONS:

        print("\n10 ta savol allaqachon mavjud.")

        print(
            "Qayta generatsiya qilinmaydi."
        )

        print(
            f"Natija: {OUTPUT_FILE}"
        )

        return

    # Qaysi batchdan boshlashni aniqlash
    start_batch = current_count // BATCH_SIZE

    print(
        f"\nMavjud savollar: {current_count}"
    )

    print(
        f"Qolgan savollar: {TOTAL_QUESTIONS - current_count}"
    )

    print(
        f"Boshlanadigan batch: {start_batch + 1}"
    )

    # Faqat bajarilmagan batchlar
    for batch_index in range(start_batch, len(batches)):

        batch = batches[batch_index]

        print(
            f"\n--- {batch['name']} boshlandi ---"
        )

        success = False

        for attempt in range(MAX_ATTEMPTS):

            print(
                f"\nUrinish {attempt + 1}/{MAX_ATTEMPTS}"
            )

            try:

                # 1. Generatsiya
                questions = generate_batch(
                    batch,
                    all_questions
                )

                # 2. Texnik tekshiruv
                errors = validate_questions(
                    questions,
                    all_questions,
                    batch["distribution"]
                )

                if errors:

                    print(
                        "\nTEXNIK VALIDATSIYA XATOLARI:"
                    )

                    for error in errors:

                        print("-", error)

                    if attempt < MAX_ATTEMPTS - 1:

                        print(
                            "AI'dan qayta so'raladi."
                        )

                        time.sleep(3)
                        continue

                    break

                # 3. Umumiy sonni tekshirish
                if len(questions) != BATCH_SIZE:

                    raise ValueError(
                        "Batchda aynan 5 ta savol bo'lishi kerak."
                    )

                if (
                    len(all_questions) + len(questions)
                    > TOTAL_QUESTIONS
                ):

                    raise ValueError(
                        "Savollar soni 10 tadan oshib ketadi."
                    )

                # 4. Ekspert tekshiruvi
                print(
                    "\nAI EKSPERT TEKSHIRUVI BOSHLANDI..."
                )

                review = review_questions(
                    questions,
                    all_questions
                )

                if (
                    not review["approved"]
                    or review["issues"]
                ):

                    print(
                        "\nEKSPERT TOPGAN MUAMMOLAR:"
                    )

                    for issue in review["issues"]:

                        print("-", issue)

                    if attempt < MAX_ATTEMPTS - 1:

                        print(
                            "Savollar qayta generatsiya qilinadi."
                        )

                        time.sleep(3)
                        continue

                    break

                # 5. Qabul qilish va saqlash
                all_questions.extend(questions)

                save_results(all_questions)

                print(
                    "\nTEXNIK TEKSHIRUV: SUCCESS"
                )

                print(
                    "AI EKSPERT TEKSHIRUVI: APPROVED"
                )

                print(
                    f"Batch savollari: {len(questions)}"
                )

                print(
                    f"Jami saqlangan: {len(all_questions)}"
                )

                success = True
                break

            except Exception as error:

                message = str(error)

                print(
                    f"XATO: {type(error).__name__}: "
                    f"{message[:500]}"
                )

                status = getattr(
                    error,
                    "status",
                    None
                )

                error_text = message.upper()

                if (
                    status == 429
                    or "RESOURCE_EXHAUSTED" in error_text
                ):

                    print(
                        "\nAPI KVOTASI CHEKLANGAN."
                    )

                    print(
                        "Jarayon to'xtatildi. "
                        "Mavjud savollar saqlangan."
                    )

                    break

                if attempt < MAX_ATTEMPTS - 1:

                    wait = 5 * (2 ** attempt)

                    print(
                        f"{wait} soniya kutamiz..."
                    )

                    time.sleep(wait)

        if not success:

            print(
                f"\n{batch['name']} bajarilmadi."
            )

            break

    # Yakuniy natija
    print(
        "\n========== YAKUNIY NATIJA =========="
    )

    print(
        f"Jami savollar: {len(all_questions)}"
    )

    print(
        f"Kutilgan savollar: {TOTAL_QUESTIONS}"
    )

    print(
        f"Yetishmayotgan savollar: "
        f"{TOTAL_QUESTIONS - len(all_questions)}"
    )

    if len(all_questions) == TOTAL_QUESTIONS:

        print(
            "\nNATIJA: 10 TA SAVOL TAYYOR."
        )

    else:

        print(
            "\nNATIJA: TEST HALI TO'LIQ TUGAMADI."
        )

    print(
        f"Natija fayli: {OUTPUT_FILE}"
    )


# ============================================================
# 11. DASTURNI ISHGA TUSHIRISH
# ============================================================

if __name__ == "__main__":

    main()
