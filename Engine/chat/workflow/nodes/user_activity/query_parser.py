from __future__ import annotations

from datetime import datetime
import json
import re
from typing import Any, Dict, List

from llm import call_llm
from vault_logger import log_error


def _understand_activity_query(
    query: str,
    history: List[Dict[str, str]],
    now_in_tz: datetime,
    user_tz: Any
) -> Dict[str, Any]:
    """
    Extracts semantic search query, target app_name (if any), and time expression
    using LLM work category 'activity_retrieval' (temp 0.0 in config.json).
    """
    current_time_str = now_in_tz.strftime("%Y-%m-%d %I:%M %p (%A)")
    prompt = f"""Extract search parameters from the user's query for screen activity retrieval.

Current Reference Time: {current_time_str} (Timezone: {user_tz})
User Query: "{query}"

Extract strictly in English:
1. "search_query": Semantic search keywords for activity text, or null if asking broadly about general activity/timeline.
2. "app_name": Specific desktop app name if mentioned or implied, else null.
3. "time_expression": Specific time phrase (e.g. "past 2 hours", "yesterday", "today"), or null if no specific time range.

Return strictly a valid JSON object matching:
{{
  "search_query": "<string or null>",
  "app_name": "<string or null>",
  "time_expression": "<string or null>"
}}
Do not include any text outside the JSON object.
"""
    try:
        raw = call_llm(prompt, work="activity_retrieval")
        cleaned = re.sub(r'```(?:json)?', '', raw).strip('` \n\r\t')
        match = re.search(r'\{[^{}]*\}', cleaned, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        return json.loads(cleaned)
    except Exception as e:
        log_error(f"[UserActivityNode] Parameter extraction fallback due to LLM parse error: {e}")
        return {
            "search_query": query,
            "app_name": None,
            "time_expression": query,
        }

