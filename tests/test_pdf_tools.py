import tempfile
import unittest
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from pdf_tools import merge_pdfs, split_pdf


class PdfToolsTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def create_pdf(self, path, page_count):
        writer = PdfWriter()
        for _ in range(page_count):
            writer.add_blank_page(width=200, height=300)
        with path.open("wb") as pdf_file:
            writer.write(pdf_file)
        return path

    def test_merge_combines_pages_in_input_order(self):
        first_pdf = self.create_pdf(self.root / "first.pdf", 2)
        second_pdf = self.create_pdf(self.root / "second.pdf", 1)
        output_pdf = self.root / "output" / "combined.pdf"

        page_count = merge_pdfs([first_pdf, second_pdf], output_pdf)

        self.assertEqual(page_count, 3)
        self.assertEqual(len(PdfReader(str(output_pdf)).pages), 3)

    def test_merge_does_not_overwrite_an_input(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 1)

        with self.assertRaisesRegex(ValueError, "different from every input"):
            merge_pdfs([input_pdf], input_pdf)

        self.assertEqual(len(PdfReader(str(input_pdf)).pages), 1)

    def test_split_writes_one_pdf_per_page(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 3)
        output_dir = self.root / "pages"

        output_paths = split_pdf(input_pdf, output_dir)

        self.assertEqual(
            [path.name for path in output_paths],
            ["source_page_001.pdf", "source_page_002.pdf", "source_page_003.pdf"],
        )
        self.assertEqual(
            [len(PdfReader(str(path)).pages) for path in output_paths], [1, 1, 1]
        )


if __name__ == "__main__":
    unittest.main()
