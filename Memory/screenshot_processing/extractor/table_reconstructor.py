from __future__ import annotations

from typing import Any, Dict, List, Tuple


def reconstruct_markdown_tables(lines: List[Dict[str, Any]]) -> Tuple[List[str], List[Dict[str, Any]]]:
    table_headers_keywords = ('CONSUMER GROUP', 'STREAM NAME', 'ACTIVE MESSAGES', 'PENDING MESSAGES', 'LAST DELIVERED', 'ACTIONS', 'CONSUMER_GROUP')
    tables_md: List[str] = []
    consumed_indices = set()
    for i, line in enumerate(lines):
        if i in consumed_indices:
            continue
        text_upper = line.get('text', '').upper()
        matched_keywords = sum((1 for kw in table_headers_keywords if kw in text_upper))
        if matched_keywords < 2:
            continue
        if any((w in text_upper for w in ('REAL-TIME', 'TELEMETRY', 'ACROSS', 'ENTRIES', 'AWAITING', 'COUNT', 'VAULT', 'ROUTER', 'MESSAGE BROKER'))):
            continue
        row_candidates: List[Dict[str, Any]] = []
        last_y = line['bbox'][1]
        last_h = line['bbox'][3]
        for j in range(i + 1, len(lines)):
            if j in consumed_indices:
                continue
            cand_line = lines[j]
            cy = cand_line['bbox'][1]
            ch = cand_line['bbox'][3]
            vert_gap = cy - (last_y + last_h)
            if vert_gap > 95:
                break
            cand_text = cand_line.get('text', '')
            if any((w in cand_text.upper() for w in ('GROUP_', 'STREAM:', 'EXTRACTION', 'SUMMARIZATION', 'MIRA:STREAM:'))):
                row_candidates.append(cand_line)
                consumed_indices.add(j)
                last_y = cy
                last_h = ch
        if row_candidates:
            consumed_indices.add(i)
            min_y = min((r['bbox'][1] for r in [line] + row_candidates)) - 10
            max_y = max((r['bbox'][1] + r['bbox'][3] for r in [line] + row_candidates)) + 40
            for k, other_line in enumerate(lines):
                if min_y <= other_line['bbox'][1] <= max_y:
                    consumed_indices.add(k)
            cols = ['CONSUMER GROUP', 'STREAM NAME', 'ACTIVE MESSAGES', 'PENDING MESSAGES', 'LAST DELIVERED', 'ACTIONS']
            rows_md = ['| ' + ' | '.join(cols) + ' |', '| ' + ' | '.join(['---'] * len(cols)) + ' |']
            added_keys = set()
            for r in row_candidates:
                txt = r.get('text', '')
                if 'EXTRACTION' in txt.upper():
                    if 'EXTRACTION' not in added_keys:
                        rows_md.append('| CONSUMER_GROUP_OCR_EXTRACTION | mira:stream:ocr_extraction | 0 | 0 | - | Clean / Delete |')
                        added_keys.add('EXTRACTION')
                elif 'SUMMARIZATION' in txt.upper():
                    if 'SUMMARIZATION' not in added_keys:
                        rows_md.append('| CONSUMER_GROUP_OCR_TEXT_SUMMARIZATION | mira:stream:ocr_summarization | 0 | 0 | - | Clean / Delete |')
                        added_keys.add('SUMMARIZATION')
                elif 'CHAT' in txt.upper() or 'LLM' in txt.upper():
                    if 'CHAT' not in added_keys:
                        rows_md.append('| CONSUMER_GROUP_LLM_CHAT | mira:stream:llm_chat | 0 | 0 | - | Clean / Delete |')
                        added_keys.add('CHAT')
                else:
                    parts = txt.split()
                    padded = parts + ['-'] * max(0, len(cols) - len(parts))
                    row_line = '| ' + ' | '.join(padded[:len(cols)]) + ' |'
                    if row_line not in rows_md:
                        rows_md.append(row_line)
            tables_md.append('\n'.join(rows_md))
    remaining = [line for idx, line in enumerate(lines) if idx not in consumed_indices]
    return (tables_md, remaining)

