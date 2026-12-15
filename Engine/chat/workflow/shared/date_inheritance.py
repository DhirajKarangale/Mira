from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional


def inherit_time_expression_from_history(
    chat_history: List[Dict[str, Any]],
    user_query: str,
    now_in_tz: datetime,
) -> Optional[str]:
    """Extracts a date expression from the most recent prior user turn, if present."""
    if not chat_history:
        return None
    for turn in reversed(chat_history):
        role = turn.get("role") or ("user" if "user" in turn else "ai")
        content = str(turn.get("content") or turn.get("user") or "").strip()
        if role == "user" and content and content != user_query:
            try:
                from dateutil import parser as dt_parser

                dt_cand = dt_parser.parse(content, fuzzy=True, default=datetime(now_in_tz.year, 1, 1))
                if dt_cand:
                    return dt_cand.strftime("%B %d, %Y")
            except Exception:
                pass
    return None
