from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

from pathlib import Path
import sys

_memory_dir = Path(__file__).resolve().parents[2]
if str(_memory_dir) not in sys.path:
    sys.path.insert(0, str(_memory_dir))
try:
    from vault_logger import log
except ImportError:
    from Memory.vault_logger import log

from .image_io import _read_image
from .ocr_filters import is_browser_application, is_mira_self_page, strip_icon_artifacts
from .ocr_tokens import extract_ocr_tokens
from .region_grouper import group_text_into_ui_regions
from .table_reconstructor import reconstruct_markdown_tables


def synthesize_markdown_from_regions(ui_regions: List[Dict[str, Any]], app_name: str='', window_title: str='', dimensions: Optional[Dict[str, int]]=None) -> str:
    if not ui_regions:
        return ''
    w_img = (dimensions.get('width', 1920) if dimensions else 1920) or 1920
    h_img = (dimensions.get('height', 1080) if dimensions else 1080) or 1080
    nav_items: List[str] = []
    sidebar_items: List[str] = []
    overview_items: List[str] = []
    metric_cards: List[str] = []
    action_buttons: List[str] = []
    url_locations: List[str] = []
    consumed_indices = set()
    for i, reg in enumerate(ui_regions):
        bx, by, bw, bh = reg.get('bbox', [0, 0, 0, 0])
        txt = reg.get('corrected_text', '').strip() or reg.get('text', '').strip()
        if not txt:
            consumed_indices.add(i)
            continue
        norm_x = bx / float(w_img)
        norm_y = by / float(h_img)
        if norm_y < 0.085 and norm_x > 0.8:
            consumed_indices.add(i)
            continue
        if re.search('^(?:Screen|Display|Resolution)?\\s*:?\\s*\\d{3,4}\\s*[xX*×]\\s*\\d{3,4}$', txt.strip(), re.I):
            consumed_indices.add(i)
            continue
        url_match = re.search('((?:https?://[^\\s\\)\\`]+|(?:127\\.0\\.0\\.1|localhost):(?:80|443|3000|5000|5173|8000|8080|900[0-9])(?:/[^\\s\\)\\`]*)?|(?:127\\.0\\.0\\.1|localhost)/(?:activity|api)[^\\s\\)\\`]*|wronrsuny[^\\s\\)\\`]*))', txt, flags=re.IGNORECASE)
        if url_match:
            raw_url = url_match.group(1).rstrip(',;)')
            clean_url = re.sub('^(?:wronrsunyactinylegs|2720[.-]05\\s*-9004|(?:\\d{1,4}[.-]){2,4}:?9004)', '127.0.0.1:9004', raw_url, flags=re.I)
            if not clean_url.startswith(('http://', 'https://', '127.0.0.1', 'localhost')):
                if '9004' in clean_url:
                    clean_url = '127.0.0.1:9004' + clean_url[clean_url.find('9004') + 4:]
            clean_url = clean_url.rstrip('./')
            if not re.search(':\\d{5}', clean_url) and len(clean_url) > 7:
                if clean_url not in url_locations:
                    url_locations.append(clean_url)
            consumed_indices.add(i)
            continue
        c_item = strip_icon_artifacts(txt)
        if not c_item or len(c_item) <= 1:
            consumed_indices.add(i)
            continue
        if norm_y < 0.12 or reg.get('type') == 'header':
            if c_item not in nav_items and c_item not in ('Bl', 'Lb', 'CoE', 'Gens', 'Gets', 'Ges'):
                nav_items.append(c_item)
            consumed_indices.add(i)
        elif (norm_x < 0.18 or reg.get('type') == 'sidebar') and (not re.search('\\b(?:\\d{1,2}\\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)|Showing\\s+\\d+-\\d+)\\b', txt, re.I)):
            clean_token = c_item.strip()
            if not clean_token.isdigit() and (not re.match('^\\d{1,5}$', clean_token)):
                if c_item not in sidebar_items:
                    sidebar_items.append(c_item)
            consumed_indices.add(i)
        elif 0.12 <= norm_y <= 0.25 and norm_x >= 0.18:
            overview_items.append(c_item)
            consumed_indices.add(i)
    card_cols: Dict[int, List[Dict[str, Any]]] = {1: [], 2: [], 3: []}
    has_stat_card_keywords = False
    for i, reg in enumerate(ui_regions):
        if i in consumed_indices:
            continue
        bx, by, bw, bh = reg.get('bbox', [0, 0, 0, 0])
        norm_x = bx / float(w_img)
        norm_y = by / float(h_img)
        txt = reg.get('corrected_text', '').strip() or reg.get('text', '').strip()
        if 0.25 <= norm_y <= 0.42:
            if any((k in txt.upper() for k in ('CONSUMER GROUPS', 'ACTIVE MESSAGES', 'PENDING MESSAGES', 'CONFIGURED', 'ACROSS', 'AWAITING'))):
                has_stat_card_keywords = True
            if norm_x < 0.35:
                card_cols[1].append(reg)
            elif norm_x < 0.65:
                card_cols[2].append(reg)
            else:
                card_cols[3].append(reg)
    if has_stat_card_keywords:
        for c_idx in (1, 2, 3):
            c_regs = card_cols[c_idx]
            if not c_regs:
                continue
            for r in c_regs:
                consumed_indices.add(ui_regions.index(r))
            c_regs.sort(key=lambda r: r['bbox'][1])
            title, val, desc = ('', '', '')
            for cr in c_regs:
                ctxt = strip_icon_artifacts(cr.get('corrected_text') or cr.get('text', ''))
                if not ctxt:
                    continue
                if any((k in ctxt.upper() for k in ('CONSUMER GROUPS', 'ACTIVE MESSAGES', 'PENDING MESSAGES'))):
                    title = ctxt
                elif ctxt.isdigit() or (len(ctxt) <= 4 and re.match('^\\d+', ctxt)):
                    val = ctxt
                elif any((k in ctxt.lower() for k in ('configured', 'across', 'awaiting', 'redis', 'stream'))):
                    desc = ctxt
                elif not title:
                    title = ctxt
                elif not val:
                    val = ctxt
                else:
                    desc = ctxt
            if title:
                card_str = f'**{title}**'
                if val:
                    card_str += f': {val}'
                if desc:
                    card_str += f' ({desc})'
                metric_cards.append(card_str)
    for i, reg in enumerate(ui_regions):
        if i in consumed_indices:
            continue
        txt = reg.get('corrected_text', '').strip() or reg.get('text', '').strip()
        c_item = strip_icon_artifacts(txt)
        if not c_item:
            continue
        txt_lower = txt.lower()
        if 'stop capturing' in txt_lower:
            action_buttons.append('[Control: Stop Capturing]')
            consumed_indices.add(i)
        elif 'start capturing' in txt_lower or 'auto start' in txt_lower:
            action_buttons.append('[Control: Auto Start]')
            consumed_indices.add(i)
        elif any((btn.lower() in txt_lower for btn in ('Clean / Delete', 'Clean All Pending', 'Refresh', 'Submit', 'Save', 'Cancel', 'Confirm', 'Format Redis'))):
            action_buttons.append(f'[Control: {c_item}]')
            consumed_indices.add(i)
        elif 'search' in txt_lower and len(txt) < 40:
            action_buttons.append(f'[Search: {c_item}]')
            consumed_indices.add(i)
    unconsumed_regions = [reg for i, reg in enumerate(ui_regions) if i not in consumed_indices]
    tables_md, remaining_after_tables = reconstruct_markdown_tables(unconsumed_regions)
    main_content: List[str] = []
    last_item = None
    for reg in remaining_after_tables:
        txt = reg.get('corrected_text', '').strip() or reg.get('text', '').strip()
        c_text = strip_icon_artifacts(txt)
        if not c_text or len(c_text) <= 2:
            continue
        if re.match('^[\\d\\s\\:\\-\\_\\|\\.]+$', c_text):
            continue
        if c_text.lower() in ('key', 'key:', 'actions', 'streams', 'casts', 'format'):
            continue
        if re.search('^(?:Screen|Display|Resolution)?\\s*:?\\s*\\d{3,4}\\s*[xX*×]\\s*\\d{3,4}$', c_text.strip(), re.I):
            continue
        if c_text != last_item:
            main_content.append(c_text)
            last_item = c_text
    has_substantive = bool(nav_items or sidebar_items or overview_items or metric_cards or tables_md or action_buttons or main_content)
    if not has_substantive:
        return ''
    app_header = app_name or 'Desktop Application'
    win_header = window_title or app_header
    lines: List[str] = [f'Window: "{win_header}"', '']
    if url_locations:
        for u in url_locations:
            lines.append(f'> **URL / Location:** `{u}`')
        lines.append('')
    if nav_items:
        lines.append('## Navigation & Top Bar:')
        for ni in nav_items:
            lines.append(f'- {ni}')
        lines.append('')
    if sidebar_items:
        lines.append('## Sidebar Navigation:')
        for si in sidebar_items:
            lines.append(f'- {si}')
        lines.append('')
    if overview_items:
        lines.append('### Page Overview:')
        lines.append('- ' + ' '.join(overview_items))
        lines.append('')
    if metric_cards:
        lines.append('### Key Metrics & Overview:')
        for mc in metric_cards:
            lines.append(f'- {mc}')
        lines.append('')
    if tables_md:
        lines.append('## Data Tables:')
        for t in tables_md:
            lines.append(t)
        lines.append('')
    if action_buttons:
        lines.append('## Action Controls & Buttons:')
        for ab in action_buttons:
            lines.append(f'- {ab}')
        lines.append('')
    if main_content:
        lines.append('## Main Content:')
        for mc in main_content:
            lines.append(f'- {mc}')
        lines.append('')
    return '\n'.join(lines).strip()

def extract_structured_ocr(image_path: Union[str, Path, np.ndarray], app_name: str='', window_title: str='') -> Dict[str, Any]:
    img = _read_image(image_path)
    tokens, (w, h) = extract_ocr_tokens(img)
    is_browser = is_browser_application(app_name)
    ui_regions, filtered_regions = group_text_into_ui_regions(tokens=tokens, image_width=w, image_height=h, is_browser=is_browser, image_matrix=img)
    raw_full_text = ' '.join((t['text'] for t in tokens))
    is_mira_self = is_mira_self_page(raw_full_text, app_name)
    markdown_text = synthesize_markdown_from_regions(ui_regions=ui_regions, app_name=app_name, window_title=window_title, dimensions={'width': w, 'height': h})
    return {'raw_ocr_text': raw_full_text.strip(), 'corrected_text': markdown_text, 'extracted_text': markdown_text, 'markdown': markdown_text, 'ui_regions': ui_regions, 'filtered_regions': filtered_regions, 'tokens': tokens, 'dimensions': {'width': w, 'height': h}, 'is_browser': is_browser, 'is_mira_self_page': is_mira_self}
