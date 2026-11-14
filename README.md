# PDF Merger and Splitter

A small command-line program for merging PDF files and splitting a PDF into one file per page. It is written in Python and designed to be easy to follow for beginners.

## What you need

- Python 3.9 or newer
- The Python package in `requirements.txt` (installed in the steps below)

## Set up

Open a terminal in this project folder and create a virtual environment:

```powershell
py -m venv .venv
```

Activate it in Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

On macOS or Linux, activate it with:

```sh
source .venv/bin/activate
```

Then install the one dependency:

```sh
python -m pip install -r requirements.txt
```

If PowerShell does not allow activation, you can skip that step and run commands with `.\.venv\Scripts\python.exe` instead of `python`.

## Merge PDF files

Put the PDFs you want to merge in the project folder (or use their full paths), then run:

```sh
python pdf_tools.py merge first.pdf second.pdf
```

The output is saved as `merged.pdf`. Add more input names to merge more files;
they are combined in the order listed. Choose another output name with the short
`-o` option:

```sh
python pdf_tools.py merge first.pdf second.pdf -o combined.pdf
```

You can pass a directory (PDFs inside it are sorted by filename), a glob
pattern, or a PDF through standard input:

```sh
python pdf_tools.py merge ./invoices -o invoices.pdf
python pdf_tools.py merge "./invoices/*.pdf" -o invoices.pdf
cat first.pdf | python pdf_tools.py merge - second.pdf -o combined.pdf
```

Directory inputs include PDFs directly inside that folder, sorted by filename.
Use a recursive glob such as `"./invoices/**/*.pdf"` to include subfolders.

By default, the tool refuses to replace an existing output. Add `--overwrite`
when you intend to replace it. If a file I/O error interrupts a merge, the tool
displays the error and retries once automatically. Set a different retry count
with `--retries`, for example `--retries 3`. Invalid or damaged PDFs are reported
without repeating the same failing operation.

The command returns exit code `0` on success, `1` for file/input errors or
overwrite refusal, and `2` for corrupt or encrypted PDF data. Standard command
syntax errors also use argparse's exit code `2`. This makes it easier for
scripts to handle common failures:

```sh
python pdf_tools.py merge ./invoices -o invoices.pdf
```

In PowerShell, inspect `$LASTEXITCODE` after the command:

```powershell
if ($LASTEXITCODE -eq 1) { Write-Host "Check the file paths or output permissions" }
if ($LASTEXITCODE -eq 2) { Write-Host "Check the PDF files" }
```

## Split a PDF

This command creates an output folder and writes one PDF per page into it:

```sh
python pdf_tools.py split combined.pdf --output-dir pages
```

The output files are named `combined_page_001.pdf`, `combined_page_002.pdf`, and so on.

To split only specific pages, use a comma-separated list. Ranges are supported too:

```sh
python pdf_tools.py split combined.pdf --output-dir selected-pages --pages 1,3-5
```

This writes pages 1, 3, 4, and 5. Page numbers start at 1, and output filenames keep the original page numbers.

Split outputs are not overwritten by default. Add `--overwrite` to replace
existing page files. Both commands write each PDF to a temporary file before
replacing its destination, helping keep outputs intact if a write fails.

The merge command also checks that the output is not the same file as one of its inputs, including when both paths are hard links to the same file.

## Find duplicate files

Scan a folder and its subfolders for files that have exactly the same contents:

```sh
python pdf_tools.py find-duplicates ./documents
```

You can also provide individual files or multiple folders:

```sh
python pdf_tools.py find-duplicates ./invoices ./archive/report.pdf
```

The finder compares file sizes first, then hashes possible matches in chunks to
avoid loading entire files into memory. It only reports duplicate groups; it
never deletes or changes files.

## Run the tests

From the project folder, run:

```sh
python -m unittest discover -v
```

The tests make temporary PDFs, so you do not need to provide your own files to run them.

## Project files

- `pdf_tools.py` contains the merge/split/duplicate-finder commands.
- `tests/` contains automated tests for the core operations.
- `requirements.txt` lists the external Python package used by the program.
