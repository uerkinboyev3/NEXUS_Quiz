import tempfile
import unittest
from pathlib import Path

from docx import Document
from openpyxl import Workbook

from handlers.reader import DocumentReadError, read_file


def write_minimal_pdf(path: Path, text: str) -> None:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    objects = [
        "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        "2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        "3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        "4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(f'BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET'.encode())} >>\n"
        f"stream\nBT /F1 12 Tf 72 720 Td ({escaped}) Tj ET\nendstream\nendobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj.encode("ascii"))

    xref = len(pdf)
    pdf.extend(b"xref\n0 6\n")
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        (
            f"trailer\n<< /Size 6 /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n"
        ).encode("ascii")
    )
    path.write_bytes(pdf)


class DocumentReaderTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.dir = Path(self.tempdir.name)

    def tearDown(self):
        self.tempdir.cleanup()

    def test_pdf_extraction(self):
        path = self.dir / "sample.pdf"
        write_minimal_pdf(path, "Hello PDF extraction")
        self.assertIn("Hello PDF extraction", read_file(str(path)))

    def test_docx_preserves_paragraphs_and_tables(self):
        path = self.dir / "sample.docx"
        document = Document()
        document.add_paragraph("First DOCX paragraph")
        table = document.add_table(rows=1, cols=2)
        table.rows[0].cells[0].text = "Question"
        table.rows[0].cells[1].text = "Answer"
        document.save(path)

        text = read_file(str(path))
        self.assertIn("First DOCX paragraph", text)
        self.assertIn("Question | Answer", text)

    def test_utf8_txt_extraction(self):
        path = self.dir / "sample.txt"
        path.write_text("Bu UTF-8 matn namunasi.", encoding="utf-8")
        self.assertIn("UTF-8", read_file(str(path)))

    def test_txt_encoding_fallback(self):
        path = self.dir / "cp1251.txt"
        path.write_bytes("Салом дунё".encode("cp1251"))
        self.assertIn("Салом", read_file(str(path)))

    def test_xlsx_extraction_includes_sheet_and_values(self):
        path = self.dir / "sample.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Mavzular"
        sheet.append(["Savol", "Javob"])
        sheet.append(["Poytaxt", "Toshkent"])
        workbook.save(path)

        text = read_file(str(path))
        self.assertIn("Worksheet: Mavzular", text)
        self.assertIn("Poytaxt\tToshkent", text)

    def test_empty_file_is_rejected(self):
        path = self.dir / "empty.txt"
        path.touch()
        with self.assertRaisesRegex(DocumentReadError, "bo'sh"):
            read_file(str(path))

    def test_invalid_pdf_is_rejected(self):
        path = self.dir / "invalid.pdf"
        path.write_text("this is not a pdf", encoding="utf-8")
        with self.assertRaises(DocumentReadError):
            read_file(str(path))

    def test_image_is_not_claimed_as_ocr(self):
        path = self.dir / "image.png"
        path.write_bytes(b"not-real-png")
        with self.assertRaisesRegex(DocumentReadError, "OCR"):
            read_file(str(path))


if __name__ == "__main__":
    unittest.main()
