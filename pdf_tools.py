"""Merge PDF files or split a PDF into one file per page."""

import argparse
from contextlib import ExitStack
from pathlib import Path
from typing import Optional, Sequence

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError


def merge_pdfs(input_paths: Sequence[Path], output_path: Path) -> int:
    """Merge the input PDFs in order and return the number of pages written."""
    if not input_paths:
        raise ValueError("Provide at least one PDF to merge.")

    output_path = Path(output_path)
    resolved_output = output_path.resolve()
    resolved_inputs = [Path(path).resolve() for path in input_paths]
    if resolved_output in resolved_inputs:
        raise ValueError("The output file must be different from every input PDF.")

    writer = PdfWriter()
    with ExitStack() as stack:
        for input_path in input_paths:
            pdf_file = stack.enter_context(Path(input_path).open("rb"))
            writer.append(pdf_file)

        page_count = len(writer.pages)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("wb") as output_file:
            writer.write(output_file)

    return page_count


def split_pdf(input_path: Path, output_dir: Path) -> list[Path]:
    """Write each page of a PDF into a separate file and return their paths."""
    input_path = Path(input_path)
    output_dir = Path(output_dir)
    reader = PdfReader(str(input_path))
    output_dir.mkdir(parents=True, exist_ok=True)

    output_paths = []
    for page_number, page in enumerate(reader.pages, start=1):
        writer = PdfWriter()
        writer.add_page(page)
        output_path = output_dir / f"{input_path.stem}_page_{page_number:03d}.pdf"
        with output_path.open("wb") as output_file:
            writer.write(output_file)
        output_paths.append(output_path)

    return output_paths


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the command-line interface."""
    parser = argparse.ArgumentParser(
        description="Merge PDF files or split a PDF into individual pages."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    merge_command = commands.add_parser("merge", help="merge several PDF files")
    merge_command.add_argument("inputs", nargs="+", type=Path, help="PDF files to merge")
    merge_command.add_argument("--output", required=True, type=Path, help="merged PDF path")

    split_command = commands.add_parser("split", help="save each PDF page separately")
    split_command.add_argument("input", type=Path, help="PDF file to split")
    split_command.add_argument(
        "--output-dir", required=True, type=Path, help="folder for the page PDFs"
    )

    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "merge":
            page_count = merge_pdfs(arguments.inputs, arguments.output)
            print(f"Merged {len(arguments.inputs)} PDF file(s) into {arguments.output} ({page_count} pages).")
        else:
            output_paths = split_pdf(arguments.input, arguments.output_dir)
            print(f"Split {arguments.input} into {len(output_paths)} page file(s) in {arguments.output_dir}.")
    except (OSError, PdfReadError, ValueError) as error:
        parser.error(str(error))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
