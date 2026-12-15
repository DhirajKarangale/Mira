from __future__ import annotations

from . import tesseract_setup as _tesseract_setup
from .image_io import _read_image, extract_image_data, extract_pixels_and_grayscale
from .image_preprocess import (
    extract_text,
    extract_text_from_image,
    preprocess_image_for_ocr,
    reprocess_low_confidence_region,
)
from .markdown_synthesizer import extract_structured_ocr, synthesize_markdown_from_regions
from .ocr_filters import (
    classify_token_irrelevant,
    clean_ocr_text,
    is_browser_application,
    is_mira_self_page,
    strip_icon_artifacts,
)
from .ocr_tokens import assign_stable_region_id, extract_ocr_tokens
from .region_grouper import group_text_into_ui_regions
from .table_reconstructor import reconstruct_markdown_tables
from .tesseract_setup import _init_tesseract

__all__ = [
    "_init_tesseract",
    "_read_image",
    "is_browser_application",
    "is_mira_self_page",
    "clean_ocr_text",
    "classify_token_irrelevant",
    "preprocess_image_for_ocr",
    "reprocess_low_confidence_region",
    "extract_text",
    "extract_text_from_image",
    "extract_image_data",
    "extract_pixels_and_grayscale",
    "extract_ocr_tokens",
    "assign_stable_region_id",
    "reconstruct_markdown_tables",
    "group_text_into_ui_regions",
    "strip_icon_artifacts",
    "synthesize_markdown_from_regions",
    "extract_structured_ocr",
]
