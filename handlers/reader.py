
from pathlib import Path
from docx import Document


def read_docx(file_path: str) -> str:
    """Word hujjatidan matnni ajratib oladi."""

    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"Fayl topilmadi: {file_path}")

    if path.suffix.lower() != ".docx":
        raise ValueError("Faqat DOCX fayllar qo'llab-quvvatlanadi.")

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

    return "\n".join(paragraphs + table_text)
