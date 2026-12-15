from __future__ import annotations

import re
from typing import List, Optional


def is_browser_application(app_name: str) -> bool:
    app_lower = app_name.lower()
    return any((b in app_lower for b in ('edge', 'chrome', 'firefox', 'brave', 'opera', 'safari', 'browser')))

def is_mira_self_page(text: str, app_name: str='') -> bool:
    t_lower = text.lower()
    mira_indicators = ('127.0.0.1:9004', 'localhost:9004', '/activity/redis', '/activity/logs', '/activity/captured-data', '/activity/configurations', 'consumer_group_ocr_extraction', 'consumer_group_ocr_text_summarization', 'consumer_group_llm_chat', 'mira:stream:ocr_', 'mira:stream:llm_chat', 'real-time redis telemetry', 'vault managed')
    return any((ind in t_lower for ind in mira_indicators))

def clean_ocr_text(text: str) -> str:
    if not text:
        return ''
    t = text.strip()
    t = re.sub('\\b(?:WiRYA|IVIIRA|oMIRA|MIRAGGETENTS|MIRA\\s+LIEN)\\s*(?:\\||\\/)?\\s*(?:\\(?Gian[!\\)]?|\\(?CELENTs?\\)?)?\\b', 'MIRA CLIENT', t, flags=re.IGNORECASE)
    t = re.sub('\\bRecs\\b', 'Redis', t)
    t = re.sub('\\b4p\\s+natty\\b', 'Activity', t, flags=re.IGNORECASE)
    t = re.sub('\\b4\\s+Activity\\b', 'Activity', t, flags=re.IGNORECASE)
    t = re.sub('\\bussrcesnoxen\\b', 'MESSAGE_BROKER', t, flags=re.IGNORECASE)
    t = re.sub('\\bMIESONGS\\s*HROKER\\b', 'MESSAGE_BROKER', t, flags=re.IGNORECASE)
    t = re.sub('\\boMIRA\\b', 'MIRA', t)
    t = re.sub('\\bJobora\\s+A[P™]\\s*GS\\b', 'Jobora App', t)
    t = re.sub("Clean\\s*[‘'`]?\\s*J\\s*Delete", 'Clean / Delete', t)
    t = re.sub('Geant\\s*le[it]\\s*Delete', 'Clean / Delete', t)
    t = re.sub('\\bCONSUMERSGROUPZOGREEXTRAGTION\\b', 'CONSUMER_GROUP_OCR_EXTRACTION', t, flags=re.IGNORECASE)
    t = re.sub('\\bochwextnaction\\b', 'ocr_extraction', t, flags=re.IGNORECASE)
    t = re.sub('\\bCONSUMERSGROUPZOCGRETLEXT@\\s*SUMMARIZATION\\b', 'CONSUMER_GROUP_OCR_TEXT_SUMMARIZATION', t, flags=re.IGNORECASE)
    t = re.sub('\\biKeysPocp¥sunmanszation\\b', 'mira:stream:ocr_summarization', t, flags=re.IGNORECASE)
    t = ''.join((c for c in t if c.isprintable() or c in ('\n', '\t', ' ')))
    return ' '.join(t.split())

def classify_token_irrelevant(bbox: List[int], text: str, img_w: int, img_h: int, is_browser: bool) -> Optional[str]:
    x, y, w, h = bbox
    t_clean = text.strip()
    if y >= max(0, img_h - 48) or y / max(img_h, 1) >= 0.955:
        return 'taskbar'
    if is_browser:
        if y < 38 or y / max(img_h, 1) < 0.038:
            return 'browser_tab'
        if y / max(img_h, 1) < 0.085 and x / max(img_w, 1) > 0.8:
            return 'browser_extension_chrome'
    if w <= 32 and h <= 32:
        if not any((c.isalnum() for c in t_clean)):
            return 'symbol_noise'
        if len(t_clean) <= 2 and (not t_clean.isdigit()):
            return 'symbol_noise'
    if t_clean in ('©', '€', '€&', '+ x', 'OW x', '~', '|', 'ti}', 'A™', 'Ay', 'im)', 'xX', 'wy)', '(oe)', 'i)', 'IE', 'tit', 'oMIRA', 'sie', '(Feat)', 'aS)', 'f(D'):
        return 'symbol_noise'
    if re.match('^\\([^\\)\\s]{1,3}\\)$', t_clean):
        return 'symbol_noise'
    if re.match('^[^\\s\\(\\[\\{]{1,3}[\\)\\]\\}]$', t_clean):
        return 'symbol_noise'
    if re.match('^[a-zA-Z0-9]{1,2}\\([a-zA-Z0-9]{1,2}$', t_clean):
        return 'symbol_noise'
    if re.match('^[^\\s]{1,4}[\\!\\|\\/\\\\]+$', t_clean):
        return 'symbol_noise'
    if re.match('^[_\\W]+$', t_clean):
        return 'symbol_noise'
    if re.match('^(?:Screen:?\\s*)?\\d{3,4}\\s*[xX*×]\\s*\\d{3,4}$', t_clean, re.I):
        return 'screen_resolution_metadata'
    return None


def strip_icon_artifacts(s: str) -> str:
    if not s:
        return ''
    prev = None
    while prev != s:
        prev = s
        s = re.sub('^[^\\w\\s]+', '', s).strip()
        s = re.sub('^[a-zA-Z0-9]{1,3}[\\)\\]\\}][\\s\\!\\|\\/\\\\]*', '', s).strip()
        s = re.sub('^\\([a-zA-Z0-9]{1,3}\\)[\\s\\!\\|\\/\\\\]*', '', s).strip()
        s = re.sub('\\b(tit|sie|Gets|Ges|Gens)\\b', '', s, flags=re.I).strip()
    s = re.sub('[^\\w\\s]+$', '', s).strip()
    return s

