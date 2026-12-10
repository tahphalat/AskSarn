import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pypdf import PdfWriter

from ingest import Page, read_pdf


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "travel-policy-chat.pdf"


class ReadPdfTests(unittest.TestCase):
    def test_reimbursement_deadline_is_on_second_page(self):
        pages = read_pdf(FIXTURE)

        self.assertEqual([page.page_number for page in pages], [1, 2])
        self.assertIn("การอนุมัติการเดินทาง", pages[0].text)
        self.assertNotIn("เบิกภายใน 30 วัน", pages[0].text)
        self.assertIn(
            "ยื่นคำขอเบิกภายใน 30 วัน นับจากวันสิ้นสุดการเดินทาง",
            pages[1].text,
        )

    def test_empty_page_does_not_shift_page_numbers(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "leading-blank.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=595, height=842)
            writer.append(FIXTURE)
            writer.write(path)

            pages = read_pdf(path)

        self.assertEqual([page.page_number for page in pages], [1, 2, 3])
        self.assertEqual(pages[0], Page(1, ""))
        self.assertIn("เบิกภายใน 30 วัน", pages[2].text)
