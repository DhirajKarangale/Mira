from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any, Dict, List, Optional, Set

from chat.workflow.timezone_helper import resolve_user_timezone

from ..utils import parse_timestamp
from .freshness import determine_suggestion_count, is_same_day_as_today


def analyze_suggestions_history(
    history: List[Dict[str, Any]],
    is_weekend: bool,
    now_dt: Optional[datetime] = None,
    user_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Evaluates historical suggestions from the past two weeks:
    - Calculates overall, weekday, and weekend completion rates.
    - Determines target suggestion count to avoid overloading the user.
    - Extracts pending/unfinished tasks from yesterday's session to prioritize ongoing work.
    - Generates pacing guidance based on demonstrated completion capacity.
    """
    records_with_sugg = [
        r for r in history
        if r.get("suggestions") and len(r.get("suggestions", [])) > 0
    ]

    target_count = determine_suggestion_count(history, is_weekend=is_weekend)

    if not records_with_sugg:
        return {
            "target_count": target_count,
            "overall_rate": 0.5,
            "weekday_rate": 0.5,
            "weekend_rate": 0.5,
            "total_suggestions": 0,
            "total_completed": 0,
            "pending_from_yesterday": [],
            "pace_guidance": "No prior completion history available. Target a balanced, moderate pace.",
        }

    total_sugg = 0
    total_comp = 0
    weekend_sugg = 0
    weekend_comp = 0
    weekday_sugg = 0
    weekday_comp = 0

    for r in records_with_sugg:
        s_count = len(r.get("suggestions", []))
        c_count = len(r.get("completed", []))
        total_sugg += s_count
        total_comp += c_count

        ts_dt = parse_timestamp(r.get("date_suggestions"))
        if ts_dt:
            if ts_dt.weekday() in (5, 6):
                weekend_sugg += s_count
                weekend_comp += c_count
            else:
                weekday_sugg += s_count
                weekday_comp += c_count

    overall_rate = (total_comp / total_sugg) if total_sugg > 0 else 0.5
    weekend_rate = (weekend_comp / weekend_sugg) if weekend_sugg > 0 else overall_rate
    weekday_rate = (weekday_comp / weekday_sugg) if weekday_sugg > 0 else overall_rate

    # Find the most recent previous day's record that is NOT today
    previous_record = None
    for r in records_with_sugg:
        d_val = r.get("date_suggestions")
        if not is_same_day_as_today(d_val, user_profile):
            previous_record = r
            break

    pending_from_yesterday: List[str] = []
    if previous_record:
        prev_suggs = previous_record.get("suggestions") or []
        prev_completed = set(previous_record.get("completed") or [])
        for idx, text in enumerate(prev_suggs):
            if idx not in prev_completed and isinstance(text, str) and text.strip():
                pending_from_yesterday.append(text.strip())

    if overall_rate >= 0.75:
        pace_guidance = f"User has demonstrated high task completion ({overall_rate * 100:.0f}%). They thrive on clear, ambitious productivity."
    elif overall_rate >= 0.45:
        pace_guidance = f"User has demonstrated moderate task completion ({overall_rate * 100:.0f}%). Maintain a steady, focused daily pace."
    else:
        pace_guidance = f"User has demonstrated lower task completion ({overall_rate * 100:.0f}%). Strictly avoid overloading; prioritize 4-5 high-impact, bite-sized tasks."

    return {
        "target_count": target_count,
        "overall_rate": overall_rate,
        "weekday_rate": weekday_rate,
        "weekend_rate": weekend_rate,
        "total_suggestions": total_sugg,
        "total_completed": total_comp,
        "pending_from_yesterday": pending_from_yesterday,
        "pace_guidance": pace_guidance,
    }

