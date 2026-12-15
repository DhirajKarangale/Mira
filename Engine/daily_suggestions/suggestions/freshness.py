from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import random
from typing import Any, Dict, List, Optional

from chat.workflow.timezone_helper import resolve_user_timezone

from ..config import DEFAULT_SUGGESTIONS_INTERVAL_HOURS
from ..utils import parse_timestamp
from vault_logger import log

from ..vault_client import (
    fetch_daily_suggestions_history,
    fetch_latest_daily_suggestions,
    fetch_today_daily_suggestions,
)


def is_same_day_as_today(date_val: Any, user_profile: Optional[Dict[str, Any]] = None) -> bool:
    """
    Checks if a given timestamp falls on the same calendar day as 'today'
    in the user's configured timezone.
    """
    if not date_val:
        return False
    dt = parse_timestamp(date_val)
    if not dt:
        return False
    user_tz = resolve_user_timezone(user_profile or {})
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt_in_user_tz = dt.astimezone(user_tz)
    now_in_user_tz = datetime.now(user_tz)
    return dt_in_user_tz.date() == now_in_user_tz.date()


def is_suggestions_refresh_needed(
    record: Optional[Dict[str, Any]],
    user_profile: Optional[Dict[str, Any]] = None,
    interval_hours: float = DEFAULT_SUGGESTIONS_INTERVAL_HOURS,
) -> bool:
    """
    Checks if suggestions refresh is needed.
    Suggestions for one day are constant: if suggestions exist for today, no refresh is needed.
    Only returns True if record/suggestions are empty or if suggestions are from a previous day.
    """
    if not record:
        return True
    suggestions_data = record.get("suggestions")
    date_suggestions = record.get("date_suggestions")
    if not suggestions_data or suggestions_data == [] or suggestions_data == "[]":
        return True
    if not date_suggestions:
        return True

    # If suggestions were generated on the same calendar day, do NOT regenerate (keep constant)
    if is_same_day_as_today(date_suggestions, user_profile):
        return False

    return True


async def check_entry_has_suggestions_for_today(user_profile: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """
    Checks the daily_suggestions table in Vault to determine if we have ANY entry with
    date_suggestions data for today in the user's configured timezone.
    Returns the matching record if found, or None if no entry exists for today.
    """
    user_tz = resolve_user_timezone(user_profile or {})
    today_str = datetime.now(user_tz).strftime("%Y-%m-%d")

    # 1. Query dedicated today endpoint from Vault
    entry = await asyncio.to_thread(fetch_today_daily_suggestions, today_str)
    if entry and entry.get("suggestions") and len(entry.get("suggestions", [])) > 0:
        if is_same_day_as_today(entry.get("date_suggestions"), user_profile):
            return entry

    # 2. Check latest record
    latest = await asyncio.to_thread(fetch_latest_daily_suggestions)
    if latest and latest.get("suggestions") and len(latest.get("suggestions", [])) > 0:
        if is_same_day_as_today(latest.get("date_suggestions"), user_profile):
            return latest

    # 3. Check history of last 10 records to inspect all recent table rows
    history = await asyncio.to_thread(fetch_daily_suggestions_history, 10)
    for r in history:
        date_sugg = r.get("date_suggestions")
        suggestions = r.get("suggestions") or []
        if date_sugg and len(suggestions) > 0 and is_same_day_as_today(date_sugg, user_profile):
            return r

    return None


def determine_suggestion_count(history: List[Dict[str, Any]], is_weekend: bool) -> int:
    """
    Analyzes available suggestions from the previous two weeks (14 days):
      - Evaluates completion rates, completion dates, and weekday/weekend patterns.
      - Adjusts number based on user's demonstrated activity and completion patterns.
      - If no history exists, chooses a random number between 4 and 9.
    """
    records_with_sugg = [
        r for r in history
        if r.get("suggestions") and len(r.get("suggestions", [])) > 0
    ]

    if not records_with_sugg:
        chosen = random.randint(4, 9)
        log(f"[SuggestionsSection] No suggestions history found. Chose random count: {chosen}")
        return chosen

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
            # 5 is Saturday, 6 is Sunday
            if ts_dt.weekday() in (5, 6):
                weekend_sugg += s_count
                weekend_comp += c_count
            else:
                weekday_sugg += s_count
                weekday_comp += c_count

    overall_rate = (total_comp / total_sugg) if total_sugg > 0 else 0.5
    weekend_rate = (weekend_comp / weekend_sugg) if weekend_sugg > 0 else overall_rate
    weekday_rate = (weekday_comp / weekday_sugg) if weekday_sugg > 0 else overall_rate

    # Base count on overall completion rate
    if overall_rate >= 0.75:
        count = random.choice([7, 8, 9])
    elif overall_rate >= 0.45:
        count = random.choice([5, 6, 7])
    else:
        count = random.choice([4, 5])

    # Adjust for weekend pattern if applicable
    if is_weekend:
        if weekend_rate < weekday_rate:
            count = max(4, count - 1)
    else:
        if weekday_rate > weekend_rate and count < 8:
            count = min(9, count + 1)

    return max(4, min(count, 9))

