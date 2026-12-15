
from pathlib import Path
from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader


MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024
MIN_EXTRACTED_TEXT_LENGTH = 10
MAX_EXTRACTED_TEXT_LENGTH = 30_000


class DocumentReadError(ValueError):
    """A user-facing document reading error."""


def validate_file_size(path: Path) -> None:
    if not path.exists():
        raise DocumentReadError("Fayl topilmadi yoki o'chirilgan.")

    size = path.stat().st_size
    if size == 0:
        raise DocumentReadError("Fayl bo'sh.")

    if size > MAX_FILE_SIZE_BYTES:
        raise DocumentReadError(
            f"Fayl hajmi 20 MB dan oshmasligi kerak."
        )


def validate_extracted_text(text: str) -> str:
    normalized = text.strip()

    if len(normalized) < MIN_EXTRACTED_TEXT_LENGTH:
        raise DocumentReadError(
            "Fayldan yetarli matn ajratib bo'lmadi. "
            "Fayl bo'sh yoki o'qib bo'lmaydigan formatda."
        )

    if len(normalized) > MAX_EXTRACTED_TEXT_LENGTH:
        normalized = normalized[:MAX_EXTRACTED_TEXT_LENGTH]

    return normalized


def read_docx(file_path: str) -> str:
    path = Path(file_path)
    validate_file_size(path)

    if path.suffix.lower() != ".docx":
        raise DocumentReadError("Faqat DOCX fayllar qo'llab-quvvatlanadi.")

    try:
        document = Document(str(path))
        paragraphs = [
            paragraph.text.strip()
            for paragraph in document.paragraphs
            if paragraph.text.strip()
        ]

        table_text = []
        for table in document.tables:
            for row in table.rows:
                cells = [
                    cell.text.strip()
                    for cell in row.cells
                    if cell.text.strip()
                ]
                if cells:
                    table_text.append(" | ".join(cells))

        return validate_extracted_text("\n".join(paragraphs + table_text))
    except DocumentReadError:
        raise
    except Exception as exc:
        raise DocumentReadError("DOCX faylni o'qib bo'lmadi.") from exc


def read_pdf(file_path: str) -> str:
    path = Path(file_path)
    validate_file_size(path)

    try:
        reader = PdfReader(str(path))
        pages = [
            page.extract_text() or ""
            for page in reader.pages
        ]
        return validate_extracted_text("\n".join(pages))
    except DocumentReadError:
        raise
    except Exception as exc:
        raise DocumentReadError("PDF faylni o'qib bo'lmadi.") from exc


def read_txt(file_path: str) -> str:
    path = Path(file_path)
    validate_file_size(path)

    encodings = ("utf-8", "utf-8-sig", "cp1251", "cp1252", "latin-1")
    raw = path.read_bytes()

    for encoding in encodings:
        try:
            text = raw.decode(encoding)
            if text.strip():
                return validate_extracted_text(text)
        except (UnicodeDecodeError, LookupError):
            continue

    raise DocumentReadError("TXT faylni o'qib bo'lmadi.")


def read_xlsx(file_path: str) -> str:
    path = Path(file_path)
    validate_file_size(path)

    try:
        workbook = load_workbook(str(path), read_only=True, data_only=True)
        sections = []
        for worksheet in workbook.worksheets:
            lines = [f"[Worksheet: {worksheet.title}]"]
            for row in worksheet.iter_rows(values_only=True):
                values = [
                    "" if value is None else str(value)
                    for value in row
                ]
                if any(value.strip() for value in values):
                    lines.append("\t".join(values))
            sections.append("\n".join(lines))
        workbook.close()
        return validate_extracted_text("\n\n".join(sections))
    except DocumentReadError:
        raise
    except Exception as exc:
        raise DocumentReadError("XLSX faylni o'qib bo'lmadi.") from exc


def read_file(file_path: str) -> str:
    """Unified text extraction entry point for supported document formats."""

    path = Path(file_path)
    validate_file_size(path)
    suffix = path.suffix.lower()

    readers = {
        ".pdf": read_pdf,
        ".docx": read_docx,
        ".txt": read_txt,
        ".xlsx": read_xlsx,
    }

    if suffix in {".jpg", ".jpeg", ".png", ".webp"}:
        raise DocumentReadError(
            "Rasmdan matn o'qish (OCR) hozircha yo'q. "
            "PDF, DOCX, TXT yoki XLSX yuboring."
        )

    reader = readers.get(suffix)
    if reader is None:
        raise DocumentReadError(
            "Bu fayl turi qo'llab-quvvatlanmaydi."
        )

    return reader(str(path))
