
from handlers.reader import read_file
from ai_engine import generate_quiz


def generate_from_document(file_path: str, mode: str, count: int):
    """
    Word hujjatini o'qiydi va AI yordamida test yaratadi.
    """

    if mode not in {"existing", "mixed", "new"}:
        raise ValueError("Noto'g'ri test rejimi.")

    if not 1 <= count <= 500:
        raise ValueError("Savollar soni 1 dan 500 gacha bo'lishi kerak.")

    source_text = read_file(file_path)

    # Gemini orqali savollar yaratish
    questions = generate_quiz(
        source_text=source_text,
        mode=mode,
        count=count
    )

    if not isinstance(questions, list):
        raise ValueError("AI savollar ro'yxatini qaytarmadi.")

    if len(questions) != count:
        raise ValueError(
            f"AI {count} ta o'rniga {len(questions)} ta savol yaratdi."
        )

    # Natijalarni tekshirish
    for index, question in enumerate(questions, start=1):
        if not isinstance(question, dict):
            raise ValueError(f"{index}-savol noto'g'ri formatda.")

        if not question.get("question"):
            raise ValueError(f"{index}-savolda matn yo'q.")

        options = question.get("options")

        if not isinstance(options, list) or len(options) != 4:
            raise ValueError(
                f"{index}-savolda 4 ta javob varianti yo'q."
            )

        correct_index = question.get("correct_index")

        if (
            not isinstance(correct_index, int)
            or isinstance(correct_index, bool)
            or correct_index not in range(4)
        ):
            raise ValueError(
                f"{index}-savolning javob indeksi noto'g'ri."
            )

        question["needs_review"] = bool(
            question.get("needs_review", True)
        )

    return questions


def generate_from_docx(file_path: str, mode: str, count: int):
    """Backward-compatible name for the unified document workflow."""
    return generate_from_document(file_path, mode, count)
