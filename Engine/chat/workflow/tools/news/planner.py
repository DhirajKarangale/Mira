from __future__ import annotations

import re
from typing import Any, Dict, Optional

from .constants import (
    COMMON_CITIES_AND_REGIONS,
    DEFAULT_ARTICLES,
    DEFAULT_COUNTRY,
    DEFAULT_LANG,
    GNEWS_CATEGORY_MAP,
    GNEWS_COUNTRY_MAP,
    GNEWS_SUPPORTED_CATEGORIES,
    GNEWS_SUPPORTED_COUNTRIES,
    MAX_FREE_TIER_ARTICLES,
)
from .parsers import parse_date_range, resolve_category, resolve_country_code, sanitize_gnews_query


def plan_news_query(
    user_query: str,
    user_profile: Optional[Dict[str, Any]] = None,
    llm_plan: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Intelligently plans the GNews operation, parameters, and filters.
    Balances LLM retrieval planning (if provided) with deterministic fallbacks.
    - Routes cities, regions, specific entities, keywords, and date ranges to 'search'.
    - Routes broad headlines, categories, and country overviews to 'top-headlines'.
    - Enforces free-plan limit (max 10) and query length limit (max 200 chars).
    """
    profile = user_profile or {}
    q_lower = (user_query or "").strip().lower()
    user_default_country = resolve_country_code(profile.get("country"))

    # Initial values from LLM plan if available
    llm_op = (llm_plan.get("operation") if llm_plan else None) or ""
    llm_q = (llm_plan.get("q") if llm_plan else None)
    llm_cat = (llm_plan.get("category") if llm_plan else None)
    llm_country = (llm_plan.get("country") if llm_plan else None)
    llm_loc = (llm_plan.get("location") if llm_plan else None)
    llm_lang = (llm_plan.get("lang") if llm_plan else None) or DEFAULT_LANG
    llm_sortby = (llm_plan.get("sortby") if llm_plan else None) or "publishedAt"
    llm_time_expr = (llm_plan.get("time_expression") if llm_plan else None)
    llm_max = llm_plan.get("max_results") if llm_plan else None
    llm_page = llm_plan.get("page") if llm_plan else None
    llm_in = llm_plan.get("in") if llm_plan else None
    llm_nullable = llm_plan.get("nullable") if llm_plan else None
    llm_truncate = llm_plan.get("truncate") if llm_plan else None

    # 1. Location detection (city or region)
    detected_location: Optional[str] = llm_loc
    location_country: Optional[str] = None
    if not detected_location:
        for city, ccode in COMMON_CITIES_AND_REGIONS.items():
            if re.search(rf"\b{re.escape(city)}\b", q_lower):
                detected_location = city.title()
                location_country = ccode
                break

    # 2. Country detection
    detected_country: Optional[str] = None
    if llm_country:
        detected_country = resolve_country_code(llm_country)
    else:
        for cname, ccode in GNEWS_COUNTRY_MAP.items():
            if re.search(rf"\b{re.escape(cname)}\b", q_lower):
                detected_country = ccode
                break
        if not detected_country and location_country:
            detected_country = location_country
        if not detected_country:
            detected_country = user_default_country

    # 3. Category detection
    detected_category: Optional[str] = resolve_category(llm_cat)
    if not detected_category:
        for syn, canon in GNEWS_CATEGORY_MAP.items():
            if re.search(rf"\b{re.escape(syn)}\b", q_lower):
                detected_category = canon
                break

    # 4. Date range parsing
    time_expression = llm_time_expr
    if not time_expression:
        for t_phrase in ["yesterday", "past 24 hours", "last 24 hours", "today", "past week", "last week", "this week", "past month", "last month", "last 7 days", "last 30 days"]:
            if t_phrase in q_lower:
                time_expression = t_phrase
                break
    from_date, to_date = parse_date_range(time_expression)

    # 5. Sorting preference
    sortby = "publishedAt"
    if llm_sortby in ("relevance", "publishedAt"):
        sortby = llm_sortby
    elif any(term in q_lower for term in ["relevant", "relevance", "most relevant", "best match"]):
        sortby = "relevance"

    # 6. Search query / keywords
    search_q: Optional[str] = llm_q
    if not search_q:
        generic_stopwords = {
            "what", "whats", "what's", "is", "are", "the", "a", "an", "and", "or",
            "tell", "me", "show", "give", "latest", "breaking", "top", "trending",
            "current", "news", "headlines", "headline", "today", "now", "stories",
            "story", "updates", "update", "briefing", "daily", "happening", "going",
            "on", "can", "you", "please", "for", "with", "from", "about", "in", "of",
            "some", "any", "general", "recent", "get", "look", "up", "there", "any"
        }
        all_words = re.findall(r'\b[a-z0-9]+\b', q_lower)
        meaningful_tokens = [
            w for w in all_words
            if w not in generic_stopwords
            and w not in GNEWS_COUNTRY_MAP
            and w not in GNEWS_CATEGORY_MAP
            and len(w) > 1
        ]
        if meaningful_tokens:
            search_q = " ".join(meaningful_tokens)

    # 7. Endpoint operation determination
    # Rules:
    # - If city/location is detected -> Must use 'search' (GNews rejects cities in country parameter)
    # - If date range (from/to) is present -> Must use 'search' (top-headlines doesn't support dates)
    # - If explicit search keywords or entity query present -> Use 'search'
    # - Otherwise (broad headlines, category only, or country only) -> Use 'top-headlines'
    if llm_op in ("top_headlines", "search"):
        operation = llm_op
    elif detected_location or from_date or to_date or search_q:
        operation = "search"
    else:
        operation = "top_headlines"

    # If search endpoint is selected, assemble effective query 'q'
    final_q = search_q
    if operation == "search":
        q_parts = []
        if detected_location:
            q_parts.append(detected_location)
        if search_q and search_q.lower() != (detected_location or "").lower():
            q_parts.append(search_q)
        elif detected_category and not q_parts:
            q_parts.append(detected_category)
        
        final_q = " ".join(q_parts).strip()
        if not final_q:
            final_q = detected_category or "news"
        final_q = sanitize_gnews_query(final_q)
    else:
        # In top-headlines, 'q' is optional keywords
        if final_q:
            final_q = sanitize_gnews_query(final_q)

    # Article limit (enforcing free-plan limit of 10)
    max_count = DEFAULT_ARTICLES
    if llm_max is not None:
        try:
            max_count = max(1, min(int(llm_max), MAX_FREE_TIER_ARTICLES))
        except (ValueError, TypeError):
            max_count = DEFAULT_ARTICLES

    # Context label for user presentation
    context_parts = []
    if detected_location:
        context_parts.append(detected_location)
    elif detected_category:
        context_parts.append(detected_category.capitalize())
    if detected_country:
        context_parts.append(detected_country.upper())
    context_label = " | ".join(context_parts) if context_parts else (detected_country or DEFAULT_COUNTRY).upper()

    return {
        "operation": operation,
        "q": final_q,
        "category": detected_category if operation == "top_headlines" else None,
        "country": detected_country,
        "location": detected_location,
        "lang": llm_lang or DEFAULT_LANG,
        "from": from_date,
        "to": to_date,
        "sortby": sortby,
        "max": max_count,
        "page": max(1, int(llm_page or 1)),
        "in": llm_in,
        "nullable": llm_nullable,
        "truncate": llm_truncate,
        "context_label": context_label,
    }

