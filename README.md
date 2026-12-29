# Edit PDF

A free desktop PDF editor for Windows, Linux and macOS: word-level text editing, images and signatures, page tools, conversion and OCR.

## Download
Get the file for your system from the **Releases** page.

- Windows: run `EditPDF-windows.exe`
- Linux: `chmod +x EditPDF-linux`, then run it
- macOS (Apple silicon): unzip and open the app

The builds are unsigned, so Windows and macOS will warn on first launch.
OCR needs Tesseract; Office to PDF needs LibreOffice.

## Run from source
    pip install -r requirements.txt
    python edit_pdf.py

## Status
Early version. Keep a copy of your original files.

## Licence
AGPL-3.0 (required by PyMuPDF).
