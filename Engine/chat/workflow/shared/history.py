from __future__ import annotations

from typing import Any, Dict, List


def format_chat_history_turns(
    chat_history: List[Dict[str, Any]],
    user_name: str = "User",
    current_query: str = "",
    limit: int | None = None,
    empty_fallback: str = "No prior messages.",
) -> str:
    """Formats recent conversation turns into normalized speaker-prefixed lines."""
    items = chat_history[-limit:] if limit is not None else chat_history
    normalized: List[str] = []
    for item in items:
        role = item.get("role") or ("user" if "user" in item else "ai")
        content = item.get("content") or item.get("user") or item.get("ai") or ""
        clean_content = str(content).strip()
        if clean_content and (not current_query or clean_content != current_query):
            speaker = user_name if role == "user" else "MIRA"
            normalized.append(f"{speaker}: {clean_content}")
    return "\n".join(normalized) if normalized else empty_fallback
