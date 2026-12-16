from __future__ import annotations

from datetime import datetime
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from llm import call_llm
from vault_logger import log_error

from .reranker import tokenize_for_rerank

_FAST_APP_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"\b(?:visual\s+studio\s+code|vs\s*code|vscode)\b", "Visual Studio Code"),
    (r"\b(?:google\s+chrome|chrome)\b", "Google Chrome"),
    (r"\b(?:microsoft\s+edge|msedge|edge)\b", "Microsoft Edge"),
    (r"\b(?:antigravity(?:\s+ide)?)\b", "Antigravity"),
    (r"\b(?:discord)\b", "Discord"),
    (r"\b(?:whatsapp)\b", "WhatsApp"),
    (r"\b(?:slack)\b", "Slack"),
    (r"\b(?:notepad\+\+|notepad)\b", "Notepad"),
    (r"\b(?:postman)\b", "Postman"),
    (r"\b(?:powershell|pwsh)\b", "PowerShell"),
    (r"\b(?:windows\s+terminal|terminal)\b", "Windows Terminal"),
    (r"\b(?:firefox)\b", "Firefox"),
    (r"\b(?:spotify)\b", "Spotify"),
    (r"\b(?:teams|microsoft\s+teams)\b", "Microsoft Teams"),
    (r"\b(?:zoom)\b", "Zoom"),
    (r"\b(?:notion)\b", "Notion"),
    (r"\b(?:obsidian)\b", "Obsidian"),
    (r"\b(?:figma)\b", "Figma"),
)


def extract_activity_params_fast(query: str) -> Dict[str, Optional[str]]:
    """
    Fast 0ms deterministic extraction of app_name, focused search_query, and time_expression
    so fast-routed queries still leverage vector search, app filtering, and reranking.
    """
    q = (query or "").strip()
    if not q:
        return {"search_query": None, "app_name": None, "time_expression": None}

    q_lower = q.lower()

    # 1. Detect explicit app_name
    detected_app: Optional[str] = None
    cleaned_for_topic = q
    for pat, canonical in _FAST_APP_PATTERNS:
        if re.search(pat, q_lower):
            detected_app = canonical
            cleaned_for_topic = re.sub(pat, " ", cleaned_for_topic, flags=re.IGNORECASE)
            break

    # 2. Strip clock/date phrases before extracting topic tokens so numbers like "9 am" don't pollute search_query
    cleaned_for_topic = re.sub(
        r"\b(?:from|between|around|at|before|after|since|until|till)\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?(?:\s*(?:to|and|-)\s*\d{1,2}(?::\d{2})?\s*(?:am|pm)?)?\b",
        " ",
        cleaned_for_topic,
        flags=re.IGNORECASE,
    )
    cleaned_for_topic = re.sub(
        r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s*\d{4})?\b",
        " ",
        cleaned_for_topic,
        flags=re.IGNORECASE,
    )
    cleaned_for_topic = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", cleaned_for_topic)
    cleaned_for_topic = re.sub(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b", " ", cleaned_for_topic, flags=re.IGNORECASE)

    # Extract meaningful non-stopword topic tokens (preserving exact identifiers if present)
    topic_tokens = []
    seen = set()
    for raw_tok in re.findall(r"[a-zA-Z0-9_.\-/]{2,}", cleaned_for_topic):
        low = raw_tok.strip("._-/").lower()
        if not low or low.isdigit():
            continue
        toks = tokenize_for_rerank(raw_tok, remove_stopwords=True)
        if toks and low not in seen:
            seen.add(low)
            topic_tokens.append(raw_tok.strip(",.?!\"'"))

    search_query = " ".join(topic_tokens) if topic_tokens else None

    return {
        "search_query": search_query,
        "app_name": detected_app,
        "time_expression": q,
    }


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

