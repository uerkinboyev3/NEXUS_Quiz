
from pathlib import Path

SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".docx",
    ".xlsx",
    ".txt",
}


def is_supported_file(filename: str) -> bool:
    extension = Path(filename).suffix.lower()
    return extension in SUPPORTED_EXTENSIONS


def get_file_type(filename: str) -> str:
    extension = Path(filename).suffix.lower()

    file_types = {
        ".pdf": "PDF",
        ".jpg": "Rasm",
        ".jpeg": "Rasm",
        ".png": "Rasm",
        ".webp": "Rasm",
        ".docx": "Word",
        ".xlsx": "Excel",
        ".txt": "Matn",
    }

    return file_types.get(extension, "Noma'lum")
