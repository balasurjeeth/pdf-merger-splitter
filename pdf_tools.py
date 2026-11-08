"""Merge PDF files or split a PDF into one file per page."""

import argparse
from contextlib import ExitStack
from pathlib import Path
from typing import Optional, Sequence, Union

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError


def _paths_are_same_file(first: Path, second: Path) -> bool:
    """Check path equality and existing hard-link identity."""
    first = Path(first)
    second = Path(second)
    if first.resolve() == second.resolve():
        return True
    return first.exists() and second.exists() and first.samefile(second)


def merge_pdfs(input_paths: Sequence[Path], output_path: Path) -> int:
    """Merge the input PDFs in order and return the number of pages written."""
    if not input_paths:
        raise ValueError("Provide at least one PDF to merge.")

    output_path = Path(output_path)
    if any(_paths_are_same_file(output_path, path) for path in input_paths):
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


def split_pdf(
    input_path: Path,
    output_dir: Path,
    pages: Optional[Union[Sequence[int], str]] = None,
) -> list[Path]:
    """Write selected one-based page numbers into separate files."""
    input_path = Path(input_path)
    output_dir = Path(output_dir)
    reader = PdfReader(str(input_path))
    page_count = len(reader.pages)

    if pages is None:
        page_numbers = list(range(1, page_count + 1))
    elif isinstance(pages, str):
        page_numbers = _parse_page_selection(pages, page_count)
    else:
        page_numbers = list(pages)
        if not page_numbers:
            raise ValueError("Select at least one page to split.")
        if len(set(page_numbers)) != len(page_numbers):
            raise ValueError("A page number cannot be selected more than once.")
        if any(page_number < 1 or page_number > page_count for page_number in page_numbers):
            raise ValueError(f"Page numbers must be between 1 and {page_count}.")

    output_dir.mkdir(parents=True, exist_ok=True)

    output_paths = []
    for page_number in page_numbers:
        writer = PdfWriter()
        writer.add_page(reader.pages[page_number - 1])
        output_path = output_dir / f"{input_path.stem}_page_{page_number:03d}.pdf"
        with output_path.open("wb") as output_file:
            writer.write(output_file)
        output_paths.append(output_path)

    return output_paths


def _parse_page_selection(value: str, page_count: int) -> list[int]:
    """Parse page numbers such as '1,3-5' into a list of one-based numbers."""
    page_numbers = []
    try:
        for part in value.split(","):
            part = part.strip()
            if "-" in part:
                first, last = (int(number.strip()) for number in part.split("-", 1))
                if first > last or first < 1 or last > page_count:
                    raise ValueError
                page_numbers.extend(range(first, last + 1))
            else:
                page_number = int(part)
                if page_number < 1 or page_number > page_count:
                    raise ValueError
                page_numbers.append(page_number)
    except ValueError as error:
        raise ValueError(
            f"Pages must be between 1 and {page_count}, using numbers or ranges "
            "such as 1,3-5."
        ) from error

    if not page_numbers:
        raise ValueError("Select at least one page.")
    return page_numbers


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
    split_command.add_argument(
        "--pages",
        help="optional one-based pages to split, for example: 1,3-5",
    )

    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "merge":
            page_count = merge_pdfs(arguments.inputs, arguments.output)
            print(f"Merged {len(arguments.inputs)} PDF file(s) into {arguments.output} ({page_count} pages).")
        else:
            output_paths = split_pdf(
                arguments.input, arguments.output_dir, arguments.pages
            )
            print(f"Split {arguments.input} into {len(output_paths)} page file(s) in {arguments.output_dir}.")
    except (OSError, PdfReadError, ValueError) as error:
        parser.error(str(error))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
