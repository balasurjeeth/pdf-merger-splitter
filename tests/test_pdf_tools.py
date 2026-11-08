import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from pdf_tools import _parse_page_selection, main, merge_pdfs, split_pdf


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

    def test_merge_does_not_overwrite_a_hard_link_to_an_input(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 1)
        hard_link = self.root / "source-link.pdf"
        os.link(input_pdf, hard_link)

        with self.assertRaisesRegex(ValueError, "different from every input"):
            merge_pdfs([input_pdf], hard_link)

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

    def test_split_writes_only_selected_pages(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 5)

        output_paths = split_pdf(input_pdf, self.root / "selected", [1, 3, 5])

        self.assertEqual(
            [path.name for path in output_paths],
            ["source_page_001.pdf", "source_page_003.pdf", "source_page_005.pdf"],
        )
        self.assertEqual(
            [len(PdfReader(str(path)).pages) for path in output_paths], [1, 1, 1]
        )

    def test_split_rejects_invalid_page_numbers(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 2)

        with self.assertRaisesRegex(ValueError, "between 1 and 2"):
            split_pdf(input_pdf, self.root / "invalid", [3])
        with self.assertRaisesRegex(ValueError, "more than once"):
            split_pdf(input_pdf, self.root / "duplicate", [1, 1])

    def test_page_selection_parser_expands_ranges(self):
        self.assertEqual(_parse_page_selection("1, 3-5", 5), [1, 3, 4, 5])

    def test_page_selection_parser_rejects_reversed_range(self):
        with self.assertRaisesRegex(ValueError, "numbers or ranges"):
            _parse_page_selection("5-3", 5)

    def test_page_selection_parser_rejects_range_past_document_end(self):
        with self.assertRaisesRegex(ValueError, "between 1 and 5"):
            _parse_page_selection("1-1000000000", 5)

    def test_split_command_accepts_page_ranges(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 4)
        output_dir = self.root / "selected"
        output = io.StringIO()

        with redirect_stdout(output):
            result = main(
                [
                    "split",
                    str(input_pdf),
                    "--output-dir",
                    str(output_dir),
                    "--pages",
                    "2,4",
                ]
            )

        self.assertEqual(result, 0)
        self.assertEqual(
            sorted(path.name for path in output_dir.iterdir()),
            ["source_page_002.pdf", "source_page_004.pdf"],
        )
        self.assertIn("2 page file(s)", output.getvalue())


if __name__ == "__main__":
    unittest.main()
