from __future__ import annotations

from pathlib import Path
import re
from typing import List, Tuple, Union

import cv2
import numpy as np
import pytesseract

from pathlib import Path as _Path
import sys as _sys

_memory_dir = _Path(__file__).resolve().parents[2]
if str(_memory_dir) not in _sys.path:
    _sys.path.insert(0, str(_memory_dir))
try:
    from vault_logger import log
except ImportError:
    from Memory.vault_logger import log

from . import tesseract_setup as _tesseract_setup  # noqa: F401
from .image_io import _read_image
from .ocr_filters import clean_ocr_text


def preprocess_image_for_ocr(img: np.ndarray) -> Tuple[np.ndarray, float]:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if len(img.shape) == 3 else img
    mean_val = float(np.mean(gray))
    if mean_val < 125.0:
        gray = cv2.bitwise_not(gray)
    h, w = gray.shape[:2]
    scale_factor = 2.0 if w < 2500 and h < 1500 else 1.0
    if scale_factor > 1.0:
        scaled = cv2.resize(gray, (int(w * scale_factor), int(h * scale_factor)), interpolation=cv2.INTER_CUBIC)
    else:
        scaled = gray
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    contrasted = clahe.apply(scaled)
    return (contrasted, scale_factor)

def reprocess_low_confidence_region(img: np.ndarray, bbox: List[int], initial_text: str, confidence: float) -> str:
    has_garbage = bool(re.search('[^\\x00-\\x7F]{2,}', initial_text)) or 'LIEN' in initial_text or 'ussr' in initial_text.lower()
    if confidence >= 75.0 and (not has_garbage):
        return clean_ocr_text(initial_text)
    x, y, w, h = bbox
    h_img, w_img = img.shape[:2]
    x1 = max(0, x - 4)
    y1 = max(0, y - 4)
    x2 = min(w_img, x + w + 4)
    y2 = min(h_img, y + h + 4)
    if x2 <= x1 or y2 <= y1:
        return clean_ocr_text(initial_text)
    crop = img[y1:y2, x1:x2]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if len(crop.shape) == 3 else crop
    try:
        scale_factor = 2 if gray.shape[0] < 50 else 1
        if scale_factor > 1:
            gray = cv2.resize(gray, (gray.shape[1] * scale_factor, gray.shape[0] * scale_factor), interpolation=cv2.INTER_CUBIC)
        clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
        contrast = clahe.apply(gray)
        thresh = cv2.adaptiveThreshold(contrast, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)
        sec_text = pytesseract.image_to_string(thresh, config='--psm 6').strip()
        cleaned_sec = clean_ocr_text(sec_text)
        if cleaned_sec and len(cleaned_sec) >= 2:
            return cleaned_sec
    except Exception as e:
        log(f'Secondary OCR pass failed for bbox {bbox}: {e}')
    return clean_ocr_text(initial_text)

def extract_text_from_image(image_path: Union[str, Path, np.ndarray]) -> str:
    img = _read_image(image_path)
    try:
        preprocessed, _ = preprocess_image_for_ocr(img)
        text = pytesseract.image_to_string(preprocessed)
        return clean_ocr_text(text)
    except Exception as e:
        log(f"OCR extraction failed for '{image_path}': {e}")
        return ''
extract_text = extract_text_from_image
