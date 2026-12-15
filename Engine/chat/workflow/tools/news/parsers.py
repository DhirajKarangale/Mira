from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Optional, Tuple

from .constants import (
    DEFAULT_COUNTRY,
    GNEWS_CATEGORY_MAP,
    GNEWS_COUNTRY_MAP,
    GNEWS_SUPPORTED_CATEGORIES,
    GNEWS_SUPPORTED_COUNTRIES,
    MAX_QUERY_LENGTH,
)


def resolve_country_code(country_str: Optional[str]) -> str:
    """
    Resolves country string to a 2-letter GNews-supported ISO country code.
    Defaults to 'us' if unspecified or unrecognized.
    """
    if not country_str:
        return DEFAULT_COUNTRY
    cleaned = country_str.strip().lower()
    if cleaned in GNEWS_COUNTRY_MAP:
        return GNEWS_COUNTRY_MAP[cleaned]
    if len(cleaned) == 2 and cleaned in GNEWS_SUPPORTED_COUNTRIES:
        return cleaned
    return DEFAULT_COUNTRY


def resolve_category(cat_str: Optional[str]) -> Optional[str]:
    """Resolves and validates a category string to GNews supported categories."""
    if not cat_str:
        return None
    cleaned = cat_str.strip().lower()
    if cleaned in GNEWS_CATEGORY_MAP:
        return GNEWS_CATEGORY_MAP[cleaned]
    if cleaned in GNEWS_SUPPORTED_CATEGORIES:
        return cleaned
    return None


def sanitize_gnews_query(raw_query: Optional[str]) -> str:
    """
    Sanitizes and formats search query strings to strictly comply with GNews v4 API
    query syntax specifications (https://docs.gnews.io/endpoints/search-endpoint#query-syntax),
    preventing HTTP 400 Bad Request ('The query has a syntax error').
    """
    if not raw_query or not str(raw_query).strip():
        return ""

    q = str(raw_query).strip()

    # 1. Clean number commas (e.g. 60,000 -> 60000)
    q = re.sub(r'(?<=\d),(?=\d)', '', q)

    # 2. Check for balanced double quotes
    quote_count = q.count('"')
    if quote_count % 2 != 0:
        q = q.replace('"', ' ')

    # 3. Strip special characters that trigger syntax errors in GNews
    q = re.sub(r'[,;:?!/\\|~@#$%^&*[\]{}()+_<>=\-]', ' ', q)

    # 4. Collapse whitespace
    q = re.sub(r'\s+', ' ', q).strip()

    return q[:MAX_QUERY_LENGTH].strip()


def parse_date_range(
    time_expr: Optional[str],
    ref_dt: Optional[datetime] = None
) -> Tuple[Optional[str], Optional[str]]:
    """
    Parses natural language date expressions or ISO date strings into
    GNews-compliant ISO 8601 UTC strings: YYYY-MM-DDTHH:MM:SSZ.
    """
    if not time_expr:
        return None, None

    expr = time_expr.strip().lower()
    now_utc = ref_dt or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    else:
        now_utc = now_utc.astimezone(timezone.utc)

    # 1. "yesterday"
    if "yesterday" in expr:
        start = (now_utc - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1, microseconds=-1)
        return start.strftime("%Y-%m-%dT%H:%M:%SZ"), end.strftime("%Y-%m-%dT%H:%M:%SZ")

    # 2. "today" or "tonight"
    if "today" in expr or "tonight" in expr:
        start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        return start.strftime("%Y-%m-%dT%H:%M:%SZ"), now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    # 3. "past 24 hours" / "last 24 hours" / "24hr"
    if "24 hour" in expr or "24hr" in expr or "past day" in expr or "last day" in expr:
        start = now_utc - timedelta(hours=24)
        return start.strftime("%Y-%m-%dT%H:%M:%SZ"), now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    # 4. "past week" / "last 7 days" / "last week" / "this week"
    if "week" in expr or "7 days" in expr:
        start = now_utc - timedelta(days=7)
        return start.strftime("%Y-%m-%dT%H:%M:%SZ"), now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    # 5. "past month" / "last 30 days" / "last month"
    if "month" in expr or "30 days" in expr:
        start = now_utc - timedelta(days=30)
        return start.strftime("%Y-%m-%dT%H:%M:%SZ"), now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    # 6. "past N days" or "last N days"
    m_days = re.search(r'(?:past|last)\s+(\d{1,2})\s*days?', expr)
    if m_days:
        num = int(m_days.group(1))
        start = now_utc - timedelta(days=num)
        return start.strftime("%Y-%m-%dT%H:%M:%SZ"), now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    # 7. Explicit ISO / YYYY-MM-DD pattern: e.g. "2026-10-20 to 2026-10-25" or "2026-10-20"
    iso_matches = re.findall(r'\b\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}Z)?\b', time_expr)
    if len(iso_matches) >= 2:
        from_str = iso_matches[0]
        to_str = iso_matches[1]
        if "T" not in from_str:
            from_str = f"{from_str}T00:00:00Z"
        if "T" not in to_str:
            to_str = f"{to_str}T23:59:59Z"
        return from_str, to_str
    elif len(iso_matches) == 1:
        single = iso_matches[0]
        if "T" not in single:
            return f"{single}T00:00:00Z", f"{single}T23:59:59Z"
        return single, now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    return None, None

