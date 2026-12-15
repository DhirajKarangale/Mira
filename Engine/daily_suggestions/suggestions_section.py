from __future__ import annotations

"""Compatibility facade for the modularized daily suggestions package."""

from .suggestions import (
    analyze_suggestions_history,
    check_entry_has_suggestions_for_today,
    determine_suggestion_count,
    fetch_recent_user_goals_from_chat,
    generate_daily_suggestions_with_llm,
    is_same_day_as_today,
    is_suggestions_refresh_needed,
    parse_timestamp,
    refresh_suggestions,
    retrieve_recent_user_activity,
    retrieve_rich_activity_signals,
)

__all__ = [
    "parse_timestamp",
    "is_same_day_as_today",
    "is_suggestions_refresh_needed",
    "check_entry_has_suggestions_for_today",
    "determine_suggestion_count",
    "analyze_suggestions_history",
    "fetch_recent_user_goals_from_chat",
    "retrieve_rich_activity_signals",
    "retrieve_recent_user_activity",
    "generate_daily_suggestions_with_llm",
    "refresh_suggestions",
]
