import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter

import pdf_tools
from pdf_tools import (
    _parse_page_selection,
    find_duplicate_files,
    main,
    merge_pdfs,
    split_pdf,
)


class PdfToolsTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def create_pdf(self, path, page_count, page_width=200):
        writer = PdfWriter()
        for _ in range(page_count):
            writer.add_blank_page(width=page_width, height=300)
        with path.open("wb") as pdf_file:
            writer.write(pdf_file)
        return path

    def create_pdf_bytes(self, page_count):
        writer = PdfWriter()
        for _ in range(page_count):
            writer.add_blank_page(width=200, height=300)
        pdf_data = io.BytesIO()
        writer.write(pdf_data)
        return pdf_data.getvalue()

    def test_find_duplicate_files_groups_exact_matches_recursively(self):
        root = self.root / "documents"
        nested = root / "nested"
        nested.mkdir(parents=True)
        first = root / "first.bin"
        second = nested / "second.bin"
        different = root / "different.bin"
        first.write_bytes(b"same contents")
        second.write_bytes(b"same contents")
        different.write_bytes(b"other content")

        duplicates = find_duplicate_files([root])

        self.assertEqual(duplicates, [[first, second]])
        self.assertEqual(first.read_bytes(), b"same contents")
        self.assertEqual(second.read_bytes(), b"same contents")

    def test_find_duplicate_files_deduplicates_repeated_path_arguments(self):
        source = self.root / "source.txt"
        source.write_bytes(b"one file")

        self.assertEqual(find_duplicate_files([source, source.parent / "." / "source.txt"]), [])

    def test_find_duplicate_files_returns_no_groups_for_unique_files(self):
        first = self.root / "first.txt"
        second = self.root / "second.txt"
        first.write_text("first")
        second.write_text("second and longer")

        with patch("pdf_tools._file_sha256") as hash_file:
            self.assertEqual(find_duplicate_files([first, second]), [])

        hash_file.assert_not_called()

    def test_find_duplicate_files_rejects_missing_input(self):
        with self.assertRaisesRegex(FileNotFoundError, "No file or directory found"):
            find_duplicate_files([self.root / "missing"])

    def test_find_duplicates_command_reports_matches_without_deleting(self):
        first = self.root / "first.txt"
        second = self.root / "second.txt"
        first.write_bytes(b"duplicate")
        second.write_bytes(b"duplicate")
        output = io.StringIO()

        with redirect_stdout(output):
            result = main(["find-duplicates", str(self.root)])

        self.assertEqual(result, 0)
        self.assertIn(str(first), output.getvalue())
        self.assertIn(str(second), output.getvalue())
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())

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

    def test_merge_keeps_existing_output_when_writing_fails(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 1)
        output_pdf = self.root / "combined.pdf"
        output_pdf.write_bytes(b"previous output")

        with patch.object(PdfWriter, "write", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                merge_pdfs([input_pdf], output_pdf, overwrite=True, retries=0)

        self.assertEqual(output_pdf.read_bytes(), b"previous output")
        self.assertEqual(list(self.root.glob(".combined.pdf.*.tmp")), [])

    def test_merge_refuses_to_replace_existing_output_by_default(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 1)
        output_pdf = self.root / "combined.pdf"
        output_pdf.write_bytes(b"keep this file")

        with self.assertRaisesRegex(FileExistsError, "use --overwrite"):
            merge_pdfs([input_pdf], output_pdf)

        self.assertEqual(output_pdf.read_bytes(), b"keep this file")

    def test_merge_retries_io_error_with_a_fresh_writer(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 1)
        output_pdf = self.root / "combined.pdf"
        real_write = pdf_tools._write_pdf
        retry_messages = []
        write_attempts = 0

        def remember_retry(number, error):
            retry_messages.append((number, str(error)))

        def fail_once(writer, path):
            nonlocal write_attempts
            write_attempts += 1
            if write_attempts == 1:
                raise OSError("file is busy")
            real_write(writer, path)

        with patch(
            "pdf_tools._write_pdf",
            side_effect=fail_once,
        ) as write_pdf:
            page_count = merge_pdfs(
                [input_pdf],
                output_pdf,
                retries=1,
                on_retry=remember_retry,
            )

        self.assertEqual(page_count, 1)
        self.assertEqual(write_pdf.call_count, 2)
        self.assertEqual(retry_messages, [(1, "file is busy")])
        self.assertEqual(len(PdfReader(str(output_pdf)).pages), 1)

    def test_merge_command_accepts_short_output_option(self):
        first_pdf = self.create_pdf(self.root / "first.pdf", 1)
        second_pdf = self.create_pdf(self.root / "second.pdf", 2)
        output_pdf = self.root / "combined.pdf"
        message = io.StringIO()

        with redirect_stdout(message):
            result = main(
                [
                    "merge",
                    str(first_pdf),
                    str(second_pdf),
                    "-o",
                    str(output_pdf),
                ]
            )

        self.assertEqual(result, 0)
        self.assertEqual(len(PdfReader(str(output_pdf)).pages), 3)
        self.assertIn("3 pages", message.getvalue())

    def test_merge_command_returns_io_exit_code_for_overwrite_refusal(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 1)
        output_pdf = self.root / "combined.pdf"
        output_pdf.write_bytes(b"keep this file")
        error_output = io.StringIO()

        with redirect_stderr(error_output):
            result = main(
                ["merge", str(input_pdf), "-o", str(output_pdf)]
            )

        self.assertEqual(result, 1)
        self.assertIn("Merge not started", error_output.getvalue())
        self.assertEqual(output_pdf.read_bytes(), b"keep this file")

    def test_merge_command_notifies_and_retries_before_reporting_failure(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 1)
        output_pdf = self.root / "combined.pdf"
        output_pdf.write_bytes(b"previous output")
        error_output = io.StringIO()

        with patch("pdf_tools._write_pdf", side_effect=OSError("disk full")):
            with redirect_stderr(error_output):
                result = main(
                    [
                        "merge",
                        str(input_pdf),
                        "-o",
                        str(output_pdf),
                        "--overwrite",
                    ]
                )

        self.assertEqual(result, 1)
        self.assertIn("Retrying (1/1)", error_output.getvalue())
        self.assertIn("Merge failed after 2 attempt(s)", error_output.getvalue())
        self.assertEqual(output_pdf.read_bytes(), b"previous output")
        self.assertEqual(list(self.root.glob(".combined.pdf.*.tmp")), [])

    def test_merge_command_reports_invalid_pdf_without_retrying(self):
        invalid_pdf = self.root / "broken.pdf"
        invalid_pdf.write_bytes(b"not a PDF")
        error_output = io.StringIO()

        with redirect_stderr(error_output):
            result = main(
                [
                    "merge",
                    str(invalid_pdf),
                    "-o",
                    str(self.root / "combined.pdf"),
                ]
            )

        self.assertEqual(result, 2)
        self.assertIn("damaged or unsupported", error_output.getvalue())
        self.assertNotIn("Retrying", error_output.getvalue())

    def test_merge_command_reports_encrypted_pdf_with_pdf_exit_code(self):
        encrypted_pdf = self.root / "encrypted.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=300)
        writer.encrypt("correct-horse")
        with encrypted_pdf.open("wb") as pdf_file:
            writer.write(pdf_file)
        error_output = io.StringIO()

        with redirect_stderr(error_output):
            result = main(
                [
                    "merge",
                    str(encrypted_pdf),
                    "-o",
                    str(self.root / "combined.pdf"),
                ]
            )

        self.assertEqual(result, 2)
        self.assertIn("damaged or unsupported", error_output.getvalue())
        self.assertNotIn("Retrying", error_output.getvalue())

    def test_merge_command_returns_io_exit_code_for_missing_input(self):
        error_output = io.StringIO()

        with redirect_stderr(error_output):
            result = main(
                [
                    "merge",
                    str(self.root / "missing.pdf"),
                    "-o",
                    str(self.root / "combined.pdf"),
                ]
            )

        self.assertEqual(result, 1)
        self.assertIn("No file or path matches", error_output.getvalue())

    def test_merge_expands_directory_in_sorted_order(self):
        input_dir = self.root / "invoices"
        input_dir.mkdir()
        self.create_pdf(input_dir / "b.pdf", 2, page_width=300)
        self.create_pdf(input_dir / "A.PDF", 1, page_width=100)
        (input_dir / "notes.txt").write_text("not a PDF")
        output_pdf = self.root / "combined.pdf"
        message = io.StringIO()

        with redirect_stdout(message):
            result = main(
                ["merge", str(input_dir), "-o", str(output_pdf)]
            )

        self.assertEqual(result, 0)
        pages = PdfReader(str(output_pdf)).pages
        self.assertEqual(len(pages), 3)
        self.assertEqual([float(page.mediabox.width) for page in pages], [100, 300, 300])
        self.assertIn("2 PDF file(s)", message.getvalue())

    def test_merge_expands_glob_pattern(self):
        input_dir = self.root / "batch"
        input_dir.mkdir()
        self.create_pdf(input_dir / "one.pdf", 1)
        self.create_pdf(input_dir / "two.pdf", 1)
        output_pdf = self.root / "combined.pdf"
        message = io.StringIO()

        with redirect_stdout(message):
            result = main(
                ["merge", str(input_dir / "*.pdf"), "-o", str(output_pdf)]
            )

        self.assertEqual(result, 0)
        self.assertEqual(len(PdfReader(str(output_pdf)).pages), 2)
        self.assertIn("2 PDF file(s)", message.getvalue())

    def test_merge_accepts_pdf_from_stdin(self):
        output_pdf = self.root / "combined.pdf"
        stdin = type("FakeStdin", (), {"buffer": io.BytesIO(self.create_pdf_bytes(2))})()
        message = io.StringIO()
        error_output = io.StringIO()
        real_write = pdf_tools._write_pdf
        write_attempts = 0

        def fail_once(writer, path):
            nonlocal write_attempts
            write_attempts += 1
            if write_attempts == 1:
                raise OSError("file is busy")
            real_write(writer, path)

        with patch("pdf_tools._write_pdf", side_effect=fail_once):
            with patch("pdf_tools.sys.stdin", stdin), redirect_stdout(
                message
            ), redirect_stderr(error_output):
                result = main(["merge", "-", "-o", str(output_pdf)])

        self.assertEqual(result, 0)
        self.assertEqual(len(PdfReader(str(output_pdf)).pages), 2)
        self.assertIn("Retrying (1/1)", error_output.getvalue())

    def test_split_command_uses_pdf_error_exit_code_for_corrupt_input(self):
        broken_pdf = self.root / "broken.pdf"
        broken_pdf.write_bytes(b"not a PDF")
        error_output = io.StringIO()

        with redirect_stderr(error_output):
            result = main(
                [
                    "split",
                    str(broken_pdf),
                    "--output-dir",
                    str(self.root / "pages"),
                ]
            )

        self.assertEqual(result, 2)
        self.assertIn("PDF error", error_output.getvalue())

    def test_split_command_uses_io_exit_code_for_overwrite_refusal(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 1)
        output_dir = self.root / "pages"
        output_dir.mkdir()
        existing_output = output_dir / "source_page_001.pdf"
        existing_output.write_bytes(b"keep this file")
        error_output = io.StringIO()

        with redirect_stderr(error_output):
            result = main(
                [
                    "split",
                    str(input_pdf),
                    "--output-dir",
                    str(output_dir),
                ]
            )

        self.assertEqual(result, 1)
        self.assertIn("I/O error", error_output.getvalue())
        self.assertEqual(existing_output.read_bytes(), b"keep this file")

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

    def test_split_preserves_existing_output_by_default(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 1)
        output_dir = self.root / "pages"
        output_dir.mkdir()
        existing_output = output_dir / "source_page_001.pdf"
        existing_output.write_bytes(b"keep this file")

        with self.assertRaisesRegex(FileExistsError, "use --overwrite"):
            split_pdf(input_pdf, output_dir)

        self.assertEqual(existing_output.read_bytes(), b"keep this file")

    def test_split_can_replace_existing_outputs_when_requested(self):
        input_pdf = self.create_pdf(self.root / "source.pdf", 1)
        output_dir = self.root / "pages"
        output_dir.mkdir()
        existing_output = output_dir / "source_page_001.pdf"
        existing_output.write_bytes(b"old content")

        output_paths = split_pdf(input_pdf, output_dir, overwrite=True)

        self.assertEqual(output_paths, [existing_output])
        self.assertEqual(len(PdfReader(str(existing_output)).pages), 1)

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
