from __future__ import annotations

import os
import shutil

import pytesseract


def _init_tesseract() -> None:
    candidate_paths = [
        os.environ.get('TESSERACT_CMD', ''),
        shutil.which('tesseract'),
        '/opt/homebrew/bin/tesseract',       # macOS Apple Silicon (Homebrew)
        '/usr/local/bin/tesseract',          # macOS Intel (Homebrew)
        '/usr/bin/tesseract',                # Linux standard
        'C:\\Program Files\\Tesseract-OCR\\tesseract.exe',
        'C:\\Program Files (x86)\\Tesseract-OCR\\tesseract.exe',
        os.path.expandvars('%LOCALAPPDATA%\\Programs\\Tesseract-OCR\\tesseract.exe'),
    ]
    for candidate in candidate_paths:
        if candidate and os.path.exists(candidate):
            pytesseract.pytesseract.tesseract_cmd = candidate
            tessdata_dir = os.path.join(os.path.dirname(candidate), 'tessdata')
            if os.path.exists(tessdata_dir) and 'TESSDATA_PREFIX' not in os.environ:
                os.environ['TESSDATA_PREFIX'] = tessdata_dir
            break
_init_tesseract()
