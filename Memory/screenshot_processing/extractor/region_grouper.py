from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .image_preprocess import reprocess_low_confidence_region
from .ocr_filters import classify_token_irrelevant, clean_ocr_text
from .ocr_tokens import assign_stable_region_id


def group_text_into_ui_regions(tokens: List[Dict[str, Any]], image_width: int, image_height: int, is_browser: bool=False, image_matrix: Optional[np.ndarray]=None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    if not tokens:
        return ([], [])
    w_thresh = max(image_width, 1)
    h_thresh = max(image_height, 1)
    valid_tokens: List[Dict[str, Any]] = []
    filtered_tokens: List[Dict[str, Any]] = []
    for t in tokens:
        filter_reason = classify_token_irrelevant(t['bbox'], t['text'], w_thresh, h_thresh, is_browser)
        if filter_reason:
            t_copy = dict(t)
            t_copy['filter_reason'] = filter_reason
            filtered_tokens.append(t_copy)
        else:
            valid_tokens.append(t)
    sorted_tokens = sorted(valid_tokens, key=lambda t: (t['bbox'][1], t['bbox'][0]))
    lines: List[Dict[str, Any]] = []
    for t in sorted_tokens:
        bx, by, bw, bh = t['bbox']
        assigned = False
        for line in lines:
            lx, ly, lw, lh = line['bbox']
            same_line = abs(by - ly) <= 8 or (by >= ly - 4 and by <= ly + lh + 4)
            horiz_near = bx >= lx - 20 and bx <= lx + lw + 80
            if same_line and horiz_near:
                nx = min(lx, bx)
                ny = min(ly, by)
                nw = max(lx + lw, bx + bw) - nx
                nh = max(ly + lh, by + bh) - ny
                line['bbox'] = [nx, ny, nw, nh]
                line['tokens'].append(t)
                assigned = True
                break
        if not assigned:
            lines.append({'bbox': [bx, by, bw, bh], 'tokens': [t]})
    lines.sort(key=lambda l: (l['bbox'][1], l['bbox'][0]))
    clusters: List[Dict[str, Any]] = []
    for line in lines:
        lx, ly, lw, lh = line['bbox']
        norm_y = ly / h_thresh
        norm_x = lx / w_thresh
        if norm_y < 0.12:
            line_type = 'header'
            max_cluster_height = 70
        elif norm_x < 0.2:
            line_type = 'sidebar'
            max_cluster_height = 800
        elif 0.2 <= norm_x <= 0.8 and 0.2 <= norm_y <= 0.7 and (lw <= w_thresh * 0.6):
            line_type = 'content'
            max_cluster_height = 400
        else:
            line_type = 'content'
            max_cluster_height = 350
        assigned = False
        for c in clusters:
            cx, cy, cw, ch = c['bbox']
            c_type = c['type']
            if c_type != line_type:
                continue
            if ch + lh > max_cluster_height:
                continue
            c_is_sidebar = cx / w_thresh < 0.22
            line_is_sidebar = norm_x < 0.22
            if c_is_sidebar != line_is_sidebar:
                continue
            vert_gap = ly - (cy + ch)
            vert_ok = -5 <= vert_gap <= 18
            horiz_overlap = max(0, min(cx + cw, lx + lw) - max(cx, lx))
            horiz_ok = horiz_overlap > 0 or abs(lx - cx) <= 30
            if vert_ok and horiz_ok:
                nx = min(cx, lx)
                ny = min(cy, ly)
                nw = max(cx + cw, lx + lw) - nx
                nh = max(cy + ch, ly + lh) - ny
                c['bbox'] = [nx, ny, nw, nh]
                c['tokens'].extend(line['tokens'])
                assigned = True
                break
        if not assigned:
            clusters.append({'bbox': [lx, ly, lw, lh], 'type': line_type, 'tokens': list(line['tokens'])})
    existing_ids: set = set()
    ui_regions: List[Dict[str, Any]] = []
    for c in clusters:
        bbox = c['bbox']
        rtype = c['type']
        stable_id = assign_stable_region_id(rtype, bbox, w_thresh, h_thresh, existing_ids)
        c_tokens = c['tokens']
        raw_text = ' '.join((t['text'] for t in c_tokens))
        confs = [t['confidence'] for t in c_tokens if t.get('confidence', -1) >= 0]
        avg_conf = float(np.mean(confs)) if confs else 80.0
        if image_matrix is not None:
            corrected_text = reprocess_low_confidence_region(image_matrix, bbox, raw_text, avg_conf)
        else:
            corrected_text = clean_ocr_text(raw_text)
        ui_regions.append({'region_id': stable_id, 'type': rtype, 'bbox': bbox, 'raw_text': raw_text, 'corrected_text': corrected_text, 'text': corrected_text, 'word_count': len(c_tokens), 'confidence': round(avg_conf, 2), 'is_filtered': False, 'tokens': [{'text': t['text'], 'bbox': t['bbox'], 'confidence': t['confidence']} for t in c_tokens]})
    filtered_regions: List[Dict[str, Any]] = []
    if filtered_tokens:
        by_reason: Dict[str, List[Dict[str, Any]]] = {}
        for ft in filtered_tokens:
            by_reason.setdefault(ft['filter_reason'], []).append(ft)
        for reason, f_group in by_reason.items():
            f_text = ' '.join((t['text'] for t in f_group))
            fx = min((t['bbox'][0] for t in f_group))
            fy = min((t['bbox'][1] for t in f_group))
            fw = max((t['bbox'][0] + t['bbox'][2] for t in f_group)) - fx
            fh = max((t['bbox'][1] + t['bbox'][3] for t in f_group)) - fy
            filtered_regions.append({'region_id': f'filtered_{reason}', 'type': reason, 'bbox': [fx, fy, fw, fh], 'raw_text': f_text, 'is_filtered': True, 'filter_reason': reason})
    return (ui_regions, filtered_regions)

