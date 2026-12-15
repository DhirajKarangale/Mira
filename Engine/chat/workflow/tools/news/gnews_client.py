from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

import requests

from config import get_gnews_config
from vault_logger import log, log_error

from .constants import (
    DEFAULT_ARTICLES,
    DEFAULT_COUNTRY,
    DEFAULT_LANG,
    GNEWS_SEARCH_URL,
    GNEWS_SUPPORTED_COUNTRIES,
    GNEWS_TOP_HEADLINES_URL,
    MAX_FREE_TIER_ARTICLES,
    MAX_QUERY_LENGTH,
)
from .parsers import resolve_category, resolve_country_code, sanitize_gnews_query
from .vault_key_sync import update_vault_active_key


def fetch_news_from_gnews(
    *,
    operation: str = "top_headlines",
    country: Optional[str] = None,
    query: Optional[str] = None,
    q: Optional[str] = None,
    category: Optional[str] = None,
    lang: str = DEFAULT_LANG,
    max_results: int = DEFAULT_ARTICLES,
    page: int = 1,
    in_fields: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    sortby: str = "publishedAt",
    nullable: Optional[str] = None,
    truncate: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Executes request to GNews API v4 using either top-headlines or search endpoint.
    Supports key rotation across all configured Vault keys on rate limits (429)
    or invalid/unauthorized keys (401/403).

    PRIVACY GUARANTEE:
    MIRA uses your selected country to retrieve relevant news through GNews.
    Your personal data is not sent to GNews; only the country information required
    for the news request is used.
    """
    effective_q = sanitize_gnews_query(q or query or "")

    # 1. Resolve candidate API keys from Vault
    keys_to_attempt: List[Tuple[int, str]] = []
    if api_key:
        keys_to_attempt = [(0, api_key)]
    else:
        cfg = get_gnews_config()
        vault_keys = cfg.get("keys", [])
        current_idx = cfg.get("current_key", 0)

        if not vault_keys:
            return {
                "success": False,
                "error": "no_api_key",
                "message": (
                    "No GNews API key configured in MIRA Vault. "
                    "Please configure your GNews API key in the Tools -> News configuration tab."
                ),
                "articles": [],
                "total_articles": 0,
            }

        # Sequence keys starting with the current active key
        ordered_indices = []
        if 0 <= current_idx < len(vault_keys):
            ordered_indices.append(current_idx)
        for i in range(len(vault_keys)):
            if i not in ordered_indices:
                ordered_indices.append(i)

        keys_to_attempt = [(i, vault_keys[i]) for i in ordered_indices]

    country_code = resolve_country_code(country)
    clamped_max = max(1, min(max_results, MAX_FREE_TIER_ARTICLES))
    endpoint_url = GNEWS_SEARCH_URL if operation == "search" else GNEWS_TOP_HEADLINES_URL

    last_error_type = "unknown_error"
    last_error_msg = "Failed to retrieve news from GNews."
    had_rate_limit = False
    had_auth_failure = False

    # 2. Key Rotation Loop
    for attempt_idx, key in keys_to_attempt:
        params: Dict[str, Any] = {
            "apikey": key,
            "lang": lang or DEFAULT_LANG,
            "max": clamped_max,
        }
        if country_code:
            params["country"] = country_code
        if page and page > 1:
            params["page"] = page
        if nullable:
            params["nullable"] = nullable

        if operation == "search":
            # GNews search requires 'q'
            search_query = effective_q[:MAX_QUERY_LENGTH] if effective_q else "news"
            params["q"] = search_query
            if in_fields:
                params["in"] = in_fields
            if from_date:
                params["from"] = from_date
            if to_date:
                params["to"] = to_date
            if sortby in ("publishedAt", "relevance"):
                params["sortby"] = sortby
            if truncate:
                params["truncate"] = truncate
        else:
            # Top-headlines endpoint
            if category:
                canonical_cat = resolve_category(category)
                if canonical_cat:
                    params["category"] = canonical_cat
            if effective_q:
                params["q"] = effective_q[:MAX_QUERY_LENGTH]

        log(f"[GNews] Requesting endpoint='{operation}', params={{k: v for k, v in params.items() if k != 'apikey'}} with key index {attempt_idx}")

        try:
            resp = requests.get(
                endpoint_url,
                params=params,
                timeout=10,
                headers={"User-Agent": "MIRA-Assistant/1.0"}
            )

            if resp.status_code == 200:
                data = resp.json()
                articles = data.get("articles", [])
                total_articles = data.get("totalArticles", len(articles))

                # If we succeeded on a fallback key, persist active key update to Vault
                if not api_key and attempt_idx != keys_to_attempt[0][0]:
                    log(f"[GNews] Key failover successful! Updating active key index in Vault to {attempt_idx}.")
                    update_vault_active_key(attempt_idx)

                # Return sanitized params without API key
                safe_params = {k: v for k, v in params.items() if k != "apikey"}
                return {
                    "success": True,
                    "operation": operation,
                    "total_articles": total_articles,
                    "country": country_code,
                    "articles": articles,
                    "query_params": safe_params,
                }
            elif resp.status_code == 429:
                had_rate_limit = True
                last_error_type = "rate_limited"
                last_error_msg = "GNews API rate limit exceeded (100 requests/day per key on free tier)."
                log_error(f"[GNews] Key index {attempt_idx} rate limited (HTTP 429). Attempting rotation if remaining.")
                continue
            elif resp.status_code in (401, 403):
                had_auth_failure = True
                last_error_type = "auth_failed"
                last_error_msg = "GNews API key invalid or unauthorized. Please verify your API key in Tools -> News."
                log_error(f"[GNews] Key index {attempt_idx} unauthorized (HTTP {resp.status_code}). Attempting rotation if remaining.")
                continue
            elif resp.status_code == 400:
                # Client parameter error (e.g. invalid date format or query)
                err_text = resp.text
                log_error(f"[GNews] Bad Request (HTTP 400): {err_text}")
                # Attempt simplified alphanumeric fallback query if search failed
                simple_q = re.sub(r'[^a-zA-Z0-9\s]', ' ', effective_q).strip()
                simple_q = re.sub(r'\s+', ' ', simple_q)[:100].strip()
                if simple_q and simple_q != effective_q and operation == "search":
                    log(f"[GNews] Retrying with simplified alphanumeric query: '{simple_q}'")
                    retry_params = dict(params)
                    retry_params["q"] = simple_q
                    retry_params.pop("in", None)
                    retry_params.pop("from", None)
                    retry_params.pop("to", None)
                    try:
                        retry_resp = requests.get(
                            endpoint_url,
                            params=retry_params,
                            timeout=10,
                            headers={"User-Agent": "MIRA-Assistant/1.0"}
                        )
                        if retry_resp.status_code == 200:
                            data = retry_resp.json()
                            articles = data.get("articles", [])
                            return {
                                "success": True,
                                "operation": operation,
                                "total_articles": data.get("totalArticles", len(articles)),
                                "country": country_code,
                                "articles": articles,
                                "query_params": {k: v for k, v in retry_params.items() if k != "apikey"},
                            }
                    except Exception as retry_err:
                        log_error(f"[GNews] Simplified retry failed: {retry_err}")

                return {
                    "success": False,
                    "error": "invalid_parameters",
                    "message": "Unable to retrieve news articles matching the specified query.",
                    "articles": [],
                    "total_articles": 0,
                }
            else:
                last_error_type = f"http_{resp.status_code}"
                last_error_msg = f"GNews API request failed with status code {resp.status_code}."
                log_error(f"[GNews] HTTP error: {resp.status_code} - {resp.text}")
                continue

        except requests.exceptions.RequestException as e:
            log_error(f"[GNews] Network exception with key index {attempt_idx}: {e}")
            last_error_type = "network_error"
            last_error_msg = f"Unable to reach GNews service: {str(e)}"
            continue

    # 3. Handle exhaustion of all keys
    if had_rate_limit and not had_auth_failure:
        last_error_msg = (
            "GNews API rate limit exceeded on all configured keys (100 requests/day per key on free tier). "
            "Please add another API key in Tools -> News or try again later."
        )
    elif had_auth_failure and not had_rate_limit:
        last_error_msg = (
            "GNews API key invalid or unauthorized across all configured keys. "
            "Please verify your API keys in Tools -> News."
        )

    return {
        "success": False,
        "error": last_error_type,
        "message": last_error_msg,
        "articles": [],
        "total_articles": 0,
    }

