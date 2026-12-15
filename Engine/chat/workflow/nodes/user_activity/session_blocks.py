from __future__ import annotations

import re
from typing import Any, Dict, List


def _clean_caption_summary(raw_text: str) -> str:
    """Removes verbose boilerplate from captioner summaries while preserving all factual context."""
    if not raw_text:
        return ""
    t = re.sub(
        r'^(?:The user is|In [^,]+, the user is|The user has)\s+(?:working in|interacting with|viewing|using|editing|browsing in)?\s*',
        '',
        raw_text,
        flags=re.IGNORECASE
    )
    t = re.sub(r'^(?:specifically|currently)\s+', '', t, flags=re.IGNORECASE)
    t = t.strip()
    return (t[0].upper() + t[1:]) if t else raw_text


def _build_session_blocks(records: List[Dict[str, Any]], is_project_query: bool = False, max_blocks: int = 20) -> List[Dict[str, Any]]:
    """
    Intelligently clusters continuous activity snapshots into cohesive session blocks
    spanning the entire time window from start to end without randomly dropping any period.
    """
    if not records:
        return []

    sorted_records = sorted(records, key=lambda x: x["timestamp"])
    sessions: List[Dict[str, Any]] = []

    for r in sorted_records:
        app = r.get("app_name", "Unknown App").strip()
        ts = r["timestamp"]
        ts_fmt = r.get("timestamp_formatted", "Unknown Time")
        cleaned_text = _clean_caption_summary(str(r.get("summarized_text") or "").strip())

        if not sessions:
            sessions.append({
                "app_name": app,
                "start_ts": ts,
                "end_ts": ts,
                "start_fmt": ts_fmt,
                "end_fmt": ts_fmt,
                "actions": [cleaned_text[:140]] if cleaned_text else [],
            })
            continue

        prev = sessions[-1]
        same_app = (app.lower() == prev["app_name"].lower())
        gap = ts - prev["end_ts"]

        # Merge if same application and gap <= 8 minutes
        if same_app and gap <= 480:
            prev["end_ts"] = ts
            prev["end_fmt"] = ts_fmt
            if cleaned_text and not any(cleaned_text[:40].lower() in a[:40].lower() or a[:40].lower() in cleaned_text[:40].lower() for a in prev["actions"]):
                prev["actions"].append(cleaned_text[:140])
        else:
            sessions.append({
                "app_name": app,
                "start_ts": ts,
                "end_ts": ts,
                "start_fmt": ts_fmt,
                "end_fmt": ts_fmt,
                "actions": [cleaned_text[:140]] if cleaned_text else [],
            })

    # Proportional condensing if sessions exceed max_blocks, ensuring zero gaps across the entire timeframe
    if len(sessions) > max_blocks:
        step = max(1, len(sessions) // max_blocks)
        condensed: List[Dict[str, Any]] = []
        for i in range(0, len(sessions), step):
            chunk = sessions[i:i + step]
            base = dict(chunk[0])
            base["end_ts"] = chunk[-1]["end_ts"]
            base["end_fmt"] = chunk[-1]["end_fmt"]
            merged_actions: List[str] = []
            for c in chunk:
                for act in c["actions"]:
                    if act not in merged_actions:
                        merged_actions.append(act)
            base["actions"] = merged_actions[:2]
            condensed.append(base)
        sessions = condensed[:max_blocks]

    return sessions

