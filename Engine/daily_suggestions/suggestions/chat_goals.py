from __future__ import annotations

import logging
from typing import List

import requests

from ..config import get_vault_base_url

logger = logging.getLogger("mira.engine.daily_suggestions.suggestions_section")


def fetch_recent_user_goals_from_chat(limit_sessions: int = 3) -> List[str]:
    """
    Retrieves recent user chat messages from Vault to extract explicitly discussed
    goals, deadlines, commitments, or reminders that the user spoke to MIRA about.
    """
    vault_base = get_vault_base_url()
    goals: List[str] = []
    try:
        resp = requests.get(f"{vault_base}/chats/sessions", params={"limit": limit_sessions}, timeout=1.5)
        if resp.status_code != 200:
            return []
        data = resp.json()
        sessions = data.get("items") or []
        goal_keywords = (
            "goal", "deadline", "remind me", "need to", "have to", "finish",
            "complete", "by tomorrow", "by friday", "hackathon", "apply", "submit", "project"
        )
        for s in sessions[:limit_sessions]:
            sid = s.get("session_id")
            if not sid:
                continue
            m_resp = requests.get(f"{vault_base}/chats/sessions/{sid}", params={"limit": 10}, timeout=1.5)
            if m_resp.status_code == 200:
                messages = m_resp.json().get("items") or []
                for m in messages:
                    if m.get("role") == "user":
                        c = str(m.get("content") or "").strip()
                        c_lower = c.lower()
                        if any(gk in c_lower for gk in goal_keywords):
                            cleaned_snippet = c[:120].strip()
                            if cleaned_snippet and cleaned_snippet not in goals:
                                goals.append(cleaned_snippet)
                                if len(goals) >= 4:
                                    return goals
    except Exception as e:
        logger.debug(f"[SuggestionsSection] Chat goals extraction skipped: {e}")
    return goals

