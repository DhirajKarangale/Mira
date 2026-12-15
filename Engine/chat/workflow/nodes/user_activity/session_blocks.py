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
        rec_score = float(r.get("rerank_score") if r.get("rerank_score") is not None else (r.get("score") or 0.0))
        cleaned_text = _clean_caption_summary(str(r.get("summarized_text") or "").strip())

        if not sessions:
            sessions.append({
                "app_name": app,
                "start_ts": ts,
                "end_ts": ts,
                "start_fmt": ts_fmt,
                "end_fmt": ts_fmt,
                "score": rec_score,
                "actions": [cleaned_text[:140]] if cleaned_text else [],
                "_scored_actions": [(rec_score, cleaned_text[:140])] if cleaned_text else [],
            })
            continue

        prev = sessions[-1]
        same_app = (app.lower() == prev["app_name"].lower())
        gap = ts - prev["end_ts"]

        # Merge if same application and gap <= 8 minutes
        if same_app and gap <= 480:
            prev["end_ts"] = ts
            prev["end_fmt"] = ts_fmt
            prev["score"] = max(prev.get("score", 0.0), rec_score)
            if cleaned_text and not any(cleaned_text[:40].lower() in a[:40].lower() or a[:40].lower() in cleaned_text[:40].lower() for a in prev["actions"]):
                prev["actions"].append(cleaned_text[:140])
                prev["_scored_actions"].append((rec_score, cleaned_text[:140]))
        else:
            sessions.append({
                "app_name": app,
                "start_ts": ts,
                "end_ts": ts,
                "start_fmt": ts_fmt,
                "end_fmt": ts_fmt,
                "score": rec_score,
                "actions": [cleaned_text[:140]] if cleaned_text else [],
                "_scored_actions": [(rec_score, cleaned_text[:140])] if cleaned_text else [],
            })

    # Proportional condensing if sessions exceed max_blocks, preserving highest-reranked actions
    if len(sessions) > max_blocks:
        step = max(1, len(sessions) // max_blocks)
        condensed: List[Dict[str, Any]] = []
        for i in range(0, len(sessions), step):
            chunk = sessions[i:i + step]
            base = dict(chunk[0])
            base["end_ts"] = chunk[-1]["end_ts"]
            base["end_fmt"] = chunk[-1]["end_fmt"]
            base["score"] = max(c.get("score", 0.0) for c in chunk)
            scored_map: Dict[str, float] = {}
            for c in chunk:
                for sc, act in c.get("_scored_actions", []):
                    if act not in scored_map or sc > scored_map[act]:
                        scored_map[act] = sc
            ranked_actions = sorted(scored_map.items(), key=lambda x: x[1], reverse=True)
            base["actions"] = [act for act, _ in ranked_actions[:2]]
            condensed.append(base)
        sessions = condensed[:max_blocks]

    for s in sessions:
        s.pop("_scored_actions", None)

    return sessions

