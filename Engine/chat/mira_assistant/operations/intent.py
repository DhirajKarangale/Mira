from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from . import common as _common  # ensures sys.path initialized

logger = logging.getLogger("mira.engine.chat.mira_assistant.operations")


def is_mira_operational_query(
    query: str,
    chat_history: Optional[List[Dict[str, Any]]] = None
) -> Optional[Tuple[str, str]]:
    """
    Determines whether a query is an operational request to read or update MIRA data.
    Returns (category, action) or None.
    """
    q = query.strip().lower()

    # Exclusions: do not match general non-MIRA suggestions (e.g. food, dinner, movie)
    foreign_suggestion_topics = ("movie", "film", "book", "restaurant", "food", "dinner", "lunch", "breakfast", "gift", "song", "music", "hotel", "vacation", "trip", "travel", "game", "recipe")
    is_foreign_suggestion = any(w in q for w in foreign_suggestion_topics)
    if is_foreign_suggestion:
        return None

    # Check for candidate key token
    has_key_token = (
        bool(re.search(r"['\"`]([a-zA-Z0-9_\-\.\:\+]{16,})['\"`]", query))
        or bool(re.search(r'\b(gsk_[a-zA-Z0-9_\-]{20,}|AIzaSy[a-zA-Z0-9_\-]{20,}|sk_[a-zA-Z0-9_\-]{20,}|[a-fA-F0-9]{32,64})\b', query))
    )

    # Check if recent chat history was about API keys or Vault
    was_recent_key_chat = False
    if chat_history:
        for turn in reversed(chat_history[-3:]):
            content = str(turn.get("content") or turn.get("user") or turn.get("ai") or "").lower()
            if any(term in content for term in ("key", "keys", "vault", "gnews", "groq", "gemini", "elevenlabs")):
                was_recent_key_chat = True
                break

    # 1. API Key Check / Presence Verification
    is_presence_query = (
        bool(re.search(r'\b(is|check|does|verify|find|search|do\s+we\s+have)\b.*\b(present|preset|in\s+vault|configured|saved|exist|exists|stored)\b', q))
        or bool(re.search(r'\b(is|check|verify)\s+(?:this\s+)?key\b', q))
        or (has_key_token and any(w in q for w in ("present", "preset", "in vault", "configured", "exist", "exists", "check", "verify", "is this", "this")))
        or (has_key_token and was_recent_key_chat)
    )
    if is_presence_query and not any(w in q for w in ("add", "insert", "store", "save", "update", "delete", "remove", "clear")):
        return "API_KEYS", "check"

    # 2. Daily Suggestions Patterns
    is_suggestion_query = (
        any(term in q for term in (
            "daily suggestion", "daily suggestions", "my suggestions", "today's suggestion",
            "morning briefing", "daily briefing", "daily agenda", "suggestions checklist", "suggestion checklist",
            "continuity item", "continuity items", "action item", "action items", "daily tasks",
            "list of suggestions", "list suggestions", "show suggestions", "give suggestions",
            "suggestions here", "suggestions list"
        ))
        or bool(re.search(r'\b(?:suggestion|suggestions)\b', q) and re.search(r'\b(mark|complete|unmark|check\s*off|finish|done|toggle|refresh|regenerate|generate|history|list|show|give|fetch|view)\b', q))
        or bool(re.search(r'\b(give|show|get|list|display|view|check|see|read|fetch|what\s+are)\s+(?:me\s+)?(?:the\s+|a\s+|my\s+)?(?:list\s+of\s+|of\s+)?suggestions?\b', q))
        or bool(re.search(r'\b(?:a\s+)?list\s+of\s+suggestions?\b', q))
        or bool(re.search(r'\bsuggestions?\s+(?:here|today|now|list|for\s+today)\b', q))
        or q in ("suggestions", "suggestions list", "my suggestions", "daily suggestions", "list suggestions", "show suggestions", "give suggestions", "list of suggestions")
        or q.strip(" ?.!").endswith("suggestions")
        or q.strip(" ?.!").endswith("suggestion")
    )

    if is_suggestion_query:
        if re.search(r'\b(mark|complete|unmark|check\s+off|finish|done)\b', q) and (re.search(r'\b\d+\b', q) or "suggestion" in q):
            return "DAILY_SUGGESTIONS", "complete"
        elif any(w in q for w in ("refresh", "regenerate", "re-generate", "generate today", "generate daily", "generate", "create new", "generate new", "new suggestions", "new suggestion")):
            return "DAILY_SUGGESTIONS", "refresh"
        elif any(w in q for w in ("previous", "yesterday", "past", "history", "earlier")):
            return "DAILY_SUGGESTIONS", "history"
        else:
            return "DAILY_SUGGESTIONS", "view"

    # 3. API Key & Credential Patterns
    key_terms = (
        "api key", "api keys", "llm key", "llm keys", "ai priorities", "ai priority",
        "failover priority", "failover order", "gemini key", "groq key", "elevenlabs key",
        "gnews key", "weather key", "openweather key", "voice key", "voice keys", "credentials",
        "gnews keys", "groq keys", "gemini keys", "elevenlabs keys"
    )
    is_key_query = (
        any(term in q for term in key_terms)
        or bool(re.search(r'\b(add|update|set|change|remove|delete|clear|show|list|view|check|my|get|configured|how\s+many|how\s+manys)\s+.*keys?\b', q))
        or bool(re.search(r'\bkeys?\s+(?:configured|set|saved|in\s+vault|list)\b', q))
        or (has_key_token and any(w in q for w in ("add", "update", "set", "save", "store", "insert", "gnews", "groq", "gemini", "elevenlabs")))
        or q in ("keys", "api keys", "show keys", "my keys", "list keys", "add keys", "update keys")
    )
    if is_key_query:
        if any(w in q for w in ("priority", "failover", "reorder", "order")):
            return "API_KEYS", "priority"
        elif bool(re.search(r'\b(how\s+manys?|count|number\s+of)\b', q)):
            return "API_KEYS", "count"
        elif bool(re.search(r'\b(add|set|update|change|store|save|configure|insert|put)\b', q)):
            return "API_KEYS", "update"
        elif bool(re.search(r'\b(remove|delete|clear|erase)\b', q)):
            return "API_KEYS", "remove"
        else:
            return "API_KEYS", "list"

    # 4. Stream & Services Patterns
    if any(term in q for term in ("redis stream", "redis streams", "message broker stream", "stream status", "consumer group", "pending entries", "pel status", "mira health", "system status", "mira status", "services status", "services running", "microservices", "microservice", "stream:operator_screen", "stream:ocr")):
        return "STREAMS_AND_SERVICES", "view"

    # 5. Configuration & User Profile Patterns
    if any(term in q for term in ("user profile", "user details", "who am i in mira", "user role", "user name", "user city", "user location", "worker config", "engine workers", "engine worker", "app permissions", "app capture permissions", "app blacklist", "allowed apps", "screen capture permissions")):
        if any(w in q for w in ("update", "set", "change", "allow", "block", "blacklist", "add")):
            return "CONFIGURATIONS", "update"
        else:
            return "CONFIGURATIONS", "view"

    # 6. Database & Storage Patterns (including generic Vault inspections)
    if any(term in q for term in (
        "vault storage", "vault database", "config.db", "config storage", "database status",
        "sqlite storage", "memory knowledge bases", "how many chat sessions", "database tables",
        "database counts", "inspect vault database", "chat messages", "sqlite",
        "what is in vault", "what is stored in vault", "what data is in vault",
        "show vault", "inspect vault", "check vault", "is anything in vault", "is anything added to vault",
        "vault data", "database data", "what do we have in vault"
    )) or (bool(re.search(r'\b(vault|database|sqlite)\b', q)) and bool(re.search(r'\b(data|stored|status|tables|inspect|show|check|content)\b', q))):
        return "DATABASES", "view"

    return None

