# Bulk PDF OCR

A lightweight desktop tool for batch OCR of PDF files, built with Python and Tkinter.

## Features

- Select a folder and OCR multiple PDFs in one run
- Click-to-highlight file selection — click a file to include/exclude it
- Subfolder support with grouped section headers — click a folder header to toggle the entire folder
- Parallel processing (1–4 workers) to speed up large batches
- Overwrite originals in-place, or save alongside as `filename_OCR.pdf`
- Option to OCR only the first 10 pages (useful for quick checks on large documents)
- Cancel button to stop a batch mid-run cleanly
- Skips pages that already have a text layer — safe to re-run on a folder

## Requirements

- Python 3.9+
- Tesseract OCR (installed via conda-forge)
- `ocrmypdf` Python package

## Installation

### Windows / macOS (with Miniconda)

```bash
conda create -n pdfocr python=3.11
conda activate pdfocr
conda install -c conda-forge tesseract
pip install ocrmypdf
```

Tkinter is included with Python — no extra install needed.

### macOS (without conda)

```bash
brew install tesseract
pip install ocrmypdf
```

## Usage

```bash
conda activate pdfocr   # if using conda
python bulk_ocr.py
```

1. Click **Select Folder** to load a folder of PDFs
2. Toggle **Include subfolders** to scan recursively
3. Click files or folder headers to select/deselect
4. Choose overwrite vs. `_OCR` copy, set worker count, and click **Run OCR**

## Notes

- Workers are capped at 4 to prevent the app from saturating the CPU and impacting other work
- `deskew` is disabled for speed — enable it in `_ocr_one()` if your scans are skewed
- Language is pinned to English (`eng`). Change `language=["eng"]` in `_ocr_one()` for other languages

## Troubleshooting (Windows)

If you see `TesseractNotFoundError`, make sure your conda environment is activated before running the script. See `SETUP.txt` for full Windows setup instructions.
