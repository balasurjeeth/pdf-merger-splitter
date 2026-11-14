"""Merge PDF files or split a PDF into one file per page."""

import argparse
import hashlib
import os
import shutil
import sys
import tempfile
from contextlib import ExitStack
from glob import glob
from pathlib import Path
from typing import BinaryIO, Callable, Optional, Sequence, Union

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError

IO_ERROR_EXIT_CODE = 1
INPUT_ERROR_EXIT_CODE = 1
PDF_ERROR_EXIT_CODE = 2


def _paths_are_same_file(first: Path, second: Path) -> bool:
    """Check path equality and existing hard-link identity."""
    first = Path(first)
    second = Path(second)
    if first.resolve() == second.resolve():
        return True
    return first.exists() and second.exists() and first.samefile(second)


def _write_pdf(writer: PdfWriter, output_path: Path) -> None:
    """Write a PDF to a temporary file before replacing its destination."""
    temporary_path = None
    try:
        # Keep the temporary file beside the destination so replacement is atomic.
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=output_path.parent,
            prefix=f".{output_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            writer.write(temporary_file)
        os.replace(temporary_path, output_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def merge_pdfs(
    input_paths: Sequence[Optional[Path]],
    output_path: Path,
    overwrite: bool = False,
    retries: int = 1,
    on_retry: Optional[Callable[[int, OSError], None]] = None,
    stdin_file: Optional[BinaryIO] = None,
) -> int:
    """Merge PDFs in order, retrying temporary I/O errors once by default."""
    if not input_paths:
        raise ValueError("Provide at least one PDF to merge.")
    if retries < 0:
        raise ValueError("The retry count cannot be negative.")
    if input_paths.count(None) > 1:
        raise ValueError("Read PDF data from stdin only once.")
    if None in input_paths and stdin_file is None:
        raise ValueError("No PDF data was provided on stdin.")

    output_path = Path(output_path)
    if any(
        path is not None and _paths_are_same_file(output_path, path)
        for path in input_paths
    ):
        raise ValueError("The output file must be different from every input PDF.")
    if output_path.exists() and not overwrite:
        raise FileExistsError(
            f"Output file already exists: {output_path} "
            "(use --overwrite to replace it)."
        )

    for attempt in range(retries + 1):
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            # Start with a fresh writer each time so a failed attempt is not reused.
            writer = PdfWriter()
            with ExitStack() as stack:
                for input_path in input_paths:
                    if input_path is None:
                        if stdin_file is None:
                            raise ValueError("No PDF data was provided on stdin.")
                        # Rewind the spooled input before each retry.
                        stdin_file.seek(0)
                        pdf_file = stdin_file
                    else:
                        pdf_file = stack.enter_context(Path(input_path).open("rb"))
                    writer.append(pdf_file)

                page_count = len(writer.pages)
                _write_pdf(writer, output_path)
            return page_count
        # A file I/O problem can be temporary; malformed PDFs need user action.
        except OSError as error:
            if attempt == retries:
                raise
            if on_retry is not None:
                on_retry(attempt + 1, error)

    raise RuntimeError("The PDF merge ended unexpectedly.")


def _expand_merge_inputs(values: Sequence[str]) -> list[Optional[Path]]:
    """Expand glob patterns and directories while keeping the requested order."""
    input_paths = []
    for value in values:
        if value == "-":
            input_paths.append(None)
            continue

        matches = sorted(
            (Path(match) for match in glob(value, recursive=True)),
            key=lambda path: (str(path).casefold(), str(path)),
        )
        if not matches:
            raise FileNotFoundError(f"No file or path matches: {value}")

        for match in matches:
            if match.is_dir():
                # Directory inputs include PDFs in that folder, in stable order.
                pdf_files = sorted(
                    (
                        path
                        for path in match.iterdir()
                        if path.is_file() and path.suffix.casefold() == ".pdf"
                    ),
                    key=lambda path: (path.name.casefold(), path.name),
                )
                if not pdf_files:
                    raise ValueError(f"No PDF files found in directory: {match}")
                input_paths.extend(pdf_files)
            else:
                input_paths.append(match)

    if input_paths.count(None) > 1:
        raise ValueError("Read PDF data from stdin only once.")
    return input_paths


def _read_stdin_pdf() -> BinaryIO:
    """Spool stdin to disk after a small memory buffer for retryable reads."""
    stdin_file = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b")
    try:
        shutil.copyfileobj(sys.stdin.buffer, stdin_file)
        stdin_file.seek(0)
    except OSError:
        stdin_file.close()
        raise
    return stdin_file


def _iter_files(paths: Sequence[Path]) -> list[Path]:
    """Collect input files recursively, returning each path only once."""
    files = set()
    for path in paths:
        path = Path(path).resolve()
        if path.is_file():
            files.add(path)
        elif path.is_dir():
            def raise_walk_error(error: OSError) -> None:
                raise error

            for root, directories, filenames in os.walk(
                path, onerror=raise_walk_error
            ):
                directories.sort(key=lambda name: (name.casefold(), name))
                files.update((Path(root) / name).resolve() for name in filenames)
        else:
            raise FileNotFoundError(f"No file or directory found: {path}")
    return sorted(files, key=lambda path: (str(path).casefold(), str(path)))


def _file_sha256(path: Path) -> str:
    """Hash a file in chunks so the whole file is never loaded into memory."""
    digest = hashlib.sha256()
    with path.open("rb") as file_handle:
        for chunk in iter(lambda: file_handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_duplicate_files(paths: Sequence[Path]) -> list[list[Path]]:
    """Find groups of files with identical bytes; never changes the files."""
    files_by_size = {}
    for path in _iter_files(paths):
        files_by_size.setdefault(path.stat().st_size, []).append(path)

    duplicate_groups = []
    for same_size_files in files_by_size.values():
        if len(same_size_files) < 2:
            continue
        files_by_hash = {}
        for path in same_size_files:
            file_hash = _file_sha256(path)
            files_by_hash.setdefault(file_hash, []).append(path)
        duplicate_groups.extend(
            group for group in files_by_hash.values() if len(group) > 1
        )

    return duplicate_groups


def split_pdf(
    input_path: Path,
    output_dir: Path,
    pages: Optional[Union[Sequence[int], str]] = None,
    overwrite: bool = False,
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
        if any(
            page_number < 1 or page_number > page_count
            for page_number in page_numbers
        ):
            raise ValueError(f"Page numbers must be between 1 and {page_count}.")

    output_paths = [
        output_dir / f"{input_path.stem}_page_{page_number:03d}.pdf"
        for page_number in page_numbers
    ]
    output_dir.mkdir(parents=True, exist_ok=True)
    for output_path in output_paths:
        if _paths_are_same_file(input_path, output_path):
            raise ValueError(
                f"An output page would overwrite the source PDF: {output_path}"
            )
        if output_path.exists() and not overwrite:
            raise FileExistsError(
                f"Output file already exists: {output_path} "
                "(use --overwrite to replace it)."
            )

    for page_number, output_path in zip(page_numbers, output_paths):
        writer = PdfWriter()
        writer.add_page(reader.pages[page_number - 1])
        _write_pdf(writer, output_path)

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
    merge_command.add_argument(
        "inputs",
        nargs="+",
        help="PDF files, directories, glob patterns, or '-' for stdin",
    )
    merge_command.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("merged.pdf"),
        help="merged PDF path (default: merged.pdf)",
    )
    merge_command.add_argument(
        "--overwrite",
        action="store_true",
        help="replace the output file if it already exists",
    )
    merge_command.add_argument(
        "--retries",
        type=int,
        default=1,
        help="number of retries after a file I/O error (default: 1)",
    )

    split_command = commands.add_parser("split", help="save each PDF page separately")
    split_command.add_argument("input", type=Path, help="PDF file to split")
    split_command.add_argument(
        "--output-dir", required=True, type=Path, help="folder for the page PDFs"
    )
    split_command.add_argument(
        "--pages",
        help="optional one-based pages to split, for example: 1,3-5",
    )
    split_command.add_argument(
        "--overwrite",
        action="store_true",
        help="replace output page files that already exist",
    )

    duplicates_command = commands.add_parser(
        "find-duplicates",
        help="find files with identical contents without deleting anything",
    )
    duplicates_command.add_argument(
        "paths",
        nargs="+",
        type=Path,
        help="files or directories to scan (directories include subfolders)",
    )

    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "merge":
            attempts = 1
            input_paths = _expand_merge_inputs(arguments.inputs)
            stdin_file = _read_stdin_pdf() if None in input_paths else None

            def notify_retry(retry_number: int, error: OSError) -> None:
                nonlocal attempts
                attempts = retry_number + 1
                print(f"Merge failed: {error}", file=sys.stderr)
                print(
                    f"Retrying ({retry_number}/{arguments.retries})...",
                    file=sys.stderr,
                    flush=True,
                )

            try:
                try:
                    page_count = merge_pdfs(
                        input_paths,
                        arguments.output,
                        overwrite=arguments.overwrite,
                        retries=arguments.retries,
                        on_retry=notify_retry,
                        stdin_file=stdin_file,
                    )
                except FileExistsError as error:
                    print(f"Merge not started: {error}", file=sys.stderr)
                    return IO_ERROR_EXIT_CODE
                except PdfReadError as error:
                    print(f"Merge failed: {error}", file=sys.stderr)
                    print(
                        "One of the input PDFs may be damaged or unsupported. "
                        "The output file was not changed.",
                        file=sys.stderr,
                    )
                    return PDF_ERROR_EXIT_CODE
                except OSError as error:
                    print(
                        f"Merge failed after {attempts} attempt(s): {error}",
                        file=sys.stderr,
                    )
                    print(
                        "Check that the input PDFs are readable and the output folder "
                        "is writable. Any previous output was kept.",
                        file=sys.stderr,
                    )
                    return IO_ERROR_EXIT_CODE
                except ValueError as error:
                    print(f"Invalid merge input: {error}", file=sys.stderr)
                    return INPUT_ERROR_EXIT_CODE
            finally:
                if stdin_file is not None:
                    stdin_file.close()
            print(
                f"Merged {len(input_paths)} PDF file(s) into "
                f"{arguments.output} ({page_count} pages)."
            )
        elif arguments.command == "split":
            output_paths = split_pdf(
                arguments.input,
                arguments.output_dir,
                arguments.pages,
                overwrite=arguments.overwrite,
            )
            print(
                f"Split {arguments.input} into {len(output_paths)} page file(s) "
                f"in {arguments.output_dir}."
            )
        else:
            duplicate_groups = find_duplicate_files(arguments.paths)
            if not duplicate_groups:
                print("No duplicate files found.")
            else:
                for group_number, group in enumerate(duplicate_groups, start=1):
                    print(f"Duplicate group {group_number}:")
                    for path in group:
                        print(f"  {path}")
                print(f"Found {len(duplicate_groups)} duplicate group(s).")
    except PdfReadError as error:
        print(f"PDF error: {error}", file=sys.stderr)
        return PDF_ERROR_EXIT_CODE
    except OSError as error:
        print(f"I/O error: {error}", file=sys.stderr)
        return IO_ERROR_EXIT_CODE
    except ValueError as error:
        print(f"Input error: {error}", file=sys.stderr)
        return INPUT_ERROR_EXIT_CODE

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
