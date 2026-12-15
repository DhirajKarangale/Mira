from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict, List, Tuple, Union

import cv2
import numpy as np
import pytesseract
from pytesseract import Output

from . import tesseract_setup as _tesseract_setup  # noqa: F401
_memory_dir = Path(__file__).resolve().parents[2]
if str(_memory_dir) not in sys.path:
    sys.path.insert(0, str(_memory_dir))
try:
    from vault_logger import log
except ImportError:
    from Memory.vault_logger import log

from .image_io import _read_image
from .image_preprocess import preprocess_image_for_ocr, reprocess_low_confidence_region
from .ocr_filters import classify_token_irrelevant, clean_ocr_text, is_browser_application


def extract_ocr_tokens(image_path: Union[str, Path, np.ndarray]) -> Tuple[List[Dict[str, Any]], Tuple[int, int]]:
    img = _read_image(image_path)
    orig_h, orig_w = img.shape[:2]
    prep_img, scale = preprocess_image_for_ocr(img)
    try:
        data = pytesseract.image_to_data(prep_img, output_type=Output.DICT)
    except Exception as e:
        log(f'Tesseract image_to_data failed: {e}')
        return ([], (orig_w, orig_h))
    tokens: List[Dict[str, Any]] = []
    num_boxes = len(data.get('text', []))
    for i in range(num_boxes):
        raw_token = str(data['text'][i]).strip()
        if not raw_token:
            continue
        try:
            conf = float(data['conf'][i])
        except (ValueError, TypeError):
            conf = -1.0
        if 0 <= conf < 20.0 and len(raw_token) <= 4:
            continue
        if 0 <= conf < 12.0:
            continue
        left = int(int(data['left'][i]) / scale)
        top = int(int(data['top'][i]) / scale)
        width = int(int(data['width'][i]) / scale)
        height = int(int(data['height'][i]) / scale)
        cleaned_token = clean_ocr_text(raw_token)
        if not cleaned_token:
            continue
        tokens.append({'text': cleaned_token, 'bbox': [left, top, width, height], 'confidence': round(conf, 2) if conf >= 0 else 75.0, 'block_num': int(data.get('block_num', [0])[i]), 'line_num': int(data.get('line_num', [0])[i]), 'par_num': int(data.get('par_num', [0])[i])})
    return (tokens, (orig_w, orig_h))

def assign_stable_region_id(region_type: str, bbox: List[int], img_w: int, img_h: int, existing_ids: set) -> str:
    w_safe = max(img_w, 1)
    h_safe = max(img_h, 1)
    cx = bbox[0] + bbox[2] / 2.0
    cy = bbox[1] + bbox[3] / 2.0
    col = min(9, max(0, int(cx / w_safe * 10)))
    row = min(9, max(0, int(cy / h_safe * 10)))
    base_id = f'{region_type}_c{col}_r{row}'
    candidate = base_id
    counter = 1
    while candidate in existing_ids:
        candidate = f'{base_id}_{counter}'
        counter += 1
    existing_ids.add(candidate)
    return candidate

