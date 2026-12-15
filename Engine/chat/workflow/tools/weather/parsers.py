from __future__ import annotations

import re
from typing import Any, Optional

from .constants import DEFAULT_FORECAST_DAYS, MAX_FORECAST_DAYS, MIN_FORECAST_DAYS, WMO_WEATHER_CODES


def get_weather_description(code: Optional[int]) -> str:
    """Translates WMO weather code to human-readable condition text."""
    if code is None:
        return "Unknown"
    return WMO_WEATHER_CODES.get(int(code), f"Weather code {code}")


def validate_forecast_days(days: Any, default: int = DEFAULT_FORECAST_DAYS) -> int:
    """
    Validates and clamps requested forecast days to Open-Meteo's supported range (1 to 16 days).
    """
    if days is None:
        return default
    try:
        val = int(days)
        return max(MIN_FORECAST_DAYS, min(val, MAX_FORECAST_DAYS))
    except (ValueError, TypeError):
        return default


def parse_forecast_days_from_query(query: str, default: int = DEFAULT_FORECAST_DAYS) -> int:
    """
    Infers the requested number of forecast days from natural language user query.
    Examples:
      - 'weather today' / 'current weather' / 'temperature' -> 1
      - 'tomorrow' -> 2
      - 'next 3 days' / '3 day forecast' -> 3
      - 'this week' / 'weekly forecast' -> 7
    """
    q = (query or "").lower().strip()
    if not q:
        return default

    # Explicit numbers: "3 days", "next 5 days", "10-day forecast", "forecast for 4 days"
    match = re.search(r'\b(?:next\s+|for\s+)?(\d{1,2})\s*(?:-|\s*)days?\b', q)
    if match:
        try:
            return validate_forecast_days(int(match.group(1)), default)
        except (ValueError, TypeError):
            pass

    # "tomorrow" indicates looking ahead 2 days
    if "tomorrow" in q:
        return 2

    # "week" / "weekend" / "weekly" / "forecast" indicates 7-day outlook
    if any(k in q for k in ("week", "weekend", "forecast", "outlook", "upcoming")):
        return 7

    # "today", "current", "now", "tonight", "right now", "currently", "temperature"
    single_day_terms = ("today", "current", "currently", "now", "right now", "tonight", "this morning", "this afternoon", "this evening")
    if any(term in q for term in single_day_terms):
        return 1

    return default


def parse_location_from_query(query: str) -> Optional[str]:
    """
    Infers target city, state, or country from a natural language user query.
    Examples:
      - 'Oh Meera, just tell me the current weather and temperature of Pune, Maharashtra.' -> 'Pune, Maharashtra'
      - 'What is the weather in Pune?' -> 'Pune'
      - 'Weather forecast for Tokyo, Japan' -> 'Tokyo, Japan'
      - 'How hot is it in London right now?' -> 'London'
      - 'Is it raining outside?' -> None (indicates default user profile location)
    """
    if not query:
        return None
    q = query.strip()
    q = re.sub(r'[\?\.\!]+$', '', q).strip()

    temporal_stop_words = {
        'today', 'tomorrow', 'tonight', 'now', 'right now', 'currently',
        'this week', 'next week', 'this weekend', 'next weekend',
        'this morning', 'this afternoon', 'this evening', 'please', 'thanks', 'thank you',
        'next 24 hours', 'the weekend', 'the week', 'the day', 'outside', 'around here', 'nearby'
    }

    # Match prepositions indicating location: in, of, at, for
    match = re.search(r'\b(?:in|of|at)\s+([A-Za-z\s,.-]+)$', q, re.IGNORECASE)
    if not match:
        match = re.search(r'\b(?:in|of|at)\s+([A-Za-z\s,.-]+?)(?:\s+(?:today|tomorrow|tonight|now|right now|currently|this|next|for|please|right)|\?|$)', q, re.IGNORECASE)
    if not match:
        match = re.search(r'\bfor\s+(?!the\s+next|\d+\s*days|tomorrow|today)([A-Za-z\s,.-]+)$', q, re.IGNORECASE)

    if match:
        candidate = match.group(1).strip(' ,.-')
        candidate = re.split(r'\b(?:for|during|on|over)\b', candidate, flags=re.IGNORECASE)[0].strip(' ,.-')
        words = [w for w in candidate.split() if w.lower() not in ('the', 'a', 'an')]
        cleaned = ' '.join(words).strip(' ,.-')
        for stop in sorted(temporal_stop_words, key=len, reverse=True):
            cleaned = re.sub(r'\b' + re.escape(stop) + r'\b', '', cleaned, flags=re.IGNORECASE).strip(' ,.-')

        if cleaned and len(cleaned) >= 2 and cleaned.lower() not in temporal_stop_words:
            if not re.search(r'\b\d+\s*days?\b', cleaned, re.IGNORECASE):
                return cleaned
    return None

