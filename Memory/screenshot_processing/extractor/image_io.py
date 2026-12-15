from __future__ import annotations

import os
from pathlib import Path
from typing import Tuple, Union

import cv2
import numpy as np


def _read_image(image_path: Union[str, Path, np.ndarray]) -> np.ndarray:
    if isinstance(image_path, np.ndarray):
        return image_path
    path_str = str(image_path)
    if not os.path.exists(path_str):
        raise FileNotFoundError(f'Image not found at path: {path_str}')
    try:
        data = np.fromfile(path_str, dtype=np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:
        img = cv2.imread(path_str, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f'Unable to read or decode image file: {path_str}')
    return img


def extract_pixels_and_grayscale(image_path: Union[str, Path, np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
    img = _read_image(image_path)
    if len(img.shape) == 3:
        grayscale = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    else:
        grayscale = img
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    return (img, grayscale)
extract_image_data = extract_pixels_and_grayscale
