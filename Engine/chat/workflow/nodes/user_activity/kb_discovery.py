from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

KB_NAME_PATTERN = re.compile(r"^kb-(\d{2})_(\d{2})_(\d{4})-(\d{2})_(\d{2})_(\d{4})$")


def _get_kb_base_dir() -> Path:
    """
    Finds the central Knowledge Base storage folder from Vault or local fallback.
    """
    candidate_paths = [
        Path(r"E:\FullStack\Mira\Vault\system\knowledge_base"),
        Path(__file__).resolve().parents[5] / "Vault" / "system" / "knowledge_base",
    ]
    for p in candidate_paths:
        if p.exists() and p.is_dir():
            return p
    return candidate_paths[0]


def _find_relevant_knowledge_bases(
    start_ts: Optional[int],
    end_ts: Optional[int],
    user_tz: Any
) -> List[Path]:
    """
    Discovers all Knowledge Base folders matching 'kb-DD_MM_YYYY-DD_MM_YYYY'
    and filters those overlapping with the requested [start_ts, end_ts] window.
    Sorts chronologically descending (newest first).
    """
    kb_base = _get_kb_base_dir()
    if not kb_base.exists():
        return []

    discovered: List[Tuple[datetime, datetime, Path]] = []
    for item in kb_base.iterdir():
        if not item.is_dir():
            continue
        m = KB_NAME_PATTERN.match(item.name)
        if not m:
            continue
        try:
            d1, m1, y1 = int(m.group(1)), int(m.group(2)), int(m.group(3))
            d2, m2, y2 = int(m.group(4)), int(m.group(5)), int(m.group(6))
            dt1 = datetime(y1, m1, d1, 0, 0, 0, tzinfo=user_tz)
            dt2 = datetime(y2, m2, d2, 23, 59, 59, tzinfo=user_tz)
            discovered.append((dt1, dt2, item))
        except Exception:
            continue

    if not discovered:
        return []

    # Strictly one knowledge base per month: group by (year, month) and select canonical
    by_month: Dict[Tuple[int, int], List[Tuple[datetime, datetime, Path]]] = {}
    for dt1, dt2, p in discovered:
        key = (dt1.year, dt1.month)
        by_month.setdefault(key, []).append((dt1, dt2, p))

    unique_monthly: List[Tuple[datetime, datetime, Path]] = []
    for (y, m), kbs in by_month.items():
        if len(kbs) == 1:
            unique_monthly.append(kbs[0])
        else:
            def kb_priority(item):
                p = item[2]
                has_col = (p / "collection" / "knowledge_base" / "storage.sqlite").exists()
                return (1 if has_col else 0, item[1], item[0])
            best = max(kbs, key=kb_priority)
            unique_monthly.append(best)

    discovered = unique_monthly
    # Sort newest first
    discovered.sort(key=lambda x: (x[1], x[0]), reverse=True)

    if start_ts is None and end_ts is None:
        return [item[2] for item in discovered]

    req_start_dt = datetime.fromtimestamp(start_ts, tz=timezone.utc) if start_ts is not None else datetime.min.replace(tzinfo=timezone.utc)
    req_end_dt = datetime.fromtimestamp(end_ts, tz=timezone.utc) if end_ts is not None else datetime.max.replace(tzinfo=timezone.utc)

    matched: List[Path] = []
    for dt1, dt2, kb_path in discovered:
        # Convert to UTC for timestamp boundary comparison
        utc1 = dt1.astimezone(timezone.utc)
        utc2 = dt2.astimezone(timezone.utc)
        # Check overlap: (kb_end >= req_start) and (kb_start <= req_end)
        if utc2 >= req_start_dt and utc1 <= req_end_dt:
            matched.append(kb_path)

    # If strict date overlap gave no results, provide latest KB as fallback check
    if not matched and discovered:
        matched.append(discovered[0][2])

    return matched

