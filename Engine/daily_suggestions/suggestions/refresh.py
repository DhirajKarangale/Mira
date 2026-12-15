from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from chat.websocket import ws_manager
from chat.workflow.timezone_helper import resolve_user_timezone
from config import get_user_profile
from vault_logger import log, log_error

from ..config import DEFAULT_SUGGESTIONS_INTERVAL_HOURS
from ..vault_client import (
    fetch_daily_suggestions_history,
    fetch_latest_daily_suggestions,
    fetch_previous_daily_suggestions,
    fetch_today_daily_suggestions,
    save_daily_suggestions_data,
)
from .activity_signals import retrieve_rich_activity_signals
from .chat_goals import fetch_recent_user_goals_from_chat
from .freshness import check_entry_has_suggestions_for_today, is_suggestions_refresh_needed
from .generator import generate_daily_suggestions_with_llm
from .history_analysis import analyze_suggestions_history


async def refresh_suggestions(force: bool = False, force_regenerate: bool = False) -> List[str]:
    """
    Executes Daily Suggestions refresh:
      - Daily suggestions for a given calendar day are constant.
      - If suggestions already exist for today and force/force_regenerate is False:
        returns existing suggestions without calling LLM or overwriting completion states.
      - If today has no suggestions, or if it is a new day, or force/force_regenerate is True:
        generates personalized practical suggestions via LLM and persists them.
    """
    user_profile = await asyncio.to_thread(get_user_profile, force_refresh=True) or {}
    
    # Check if ANY entry in daily_suggestions table has date_suggestions for today
    existing_today_record = await check_entry_has_suggestions_for_today(user_profile)
    has_suggestions_today = bool(existing_today_record is not None)

    should_regenerate = force or force_regenerate
    if has_suggestions_today and not should_regenerate:
        log(
            f"[SuggestionsSection] Entry with date_suggestions for today found in daily_suggestions table "
            f"(ID {existing_today_record.get('id')}). Preserving existing constant tasks for today."
        )
        return existing_today_record.get("suggestions") or []

    log("[SuggestionsSection] No entry with date_suggestions for today found (or force regeneration). Generating daily suggestions...")

    # Protect backend: immediately stop if no LLM keys configured
    from config import CONFIG
    if not CONFIG.has_any_llm_key(force_refresh=True):
        log_error("[SuggestionsSection] No LLM API keys configured in Vault. Skipping suggestions generation to protect backend.")
        try:
            await ws_manager.broadcast_daily_suggestions_update(
                "suggestions",
                {
                    "status": "error",
                    "error": "NO_LLM_KEYS",
                    "message": "You don't have any LLM API keys configured. Please add an LLM key in Configurations > AI Config.",
                    "route": "/configurations/ai-config",
                }
            )
        except Exception:
            pass
        return []

    # Broadcast refreshing indicator
    try:
        await ws_manager.broadcast_daily_suggestions_update("suggestions", {"status": "refreshing"})
    except Exception:
        pass

    user_name = user_profile.get("user_name") or "there"
    user_tz = resolve_user_timezone(user_profile)
    now_in_tz = datetime.now(user_tz)
    is_weekend = now_in_tz.weekday() in (5, 6)

    # 1. Fetch 14-day history and analyze completion rates & pending tasks
    history = await asyncio.to_thread(fetch_daily_suggestions_history, days=14)
    history_signals = analyze_suggestions_history(history, is_weekend=is_weekend, now_dt=now_in_tz, user_profile=user_profile)
    target_count = history_signals.get("target_count") or 5

    # 2. Retrieve rich activity signals from Activity Knowledge Base (past 48 hours)
    activity_signals = await asyncio.to_thread(retrieve_rich_activity_signals, user_profile)
    activity_summary = activity_signals.get("activity_summary") or ""

    # 3. Retrieve recent chat goals/commitments from Vault if available
    chat_goals = await asyncio.to_thread(fetch_recent_user_goals_from_chat)

    log(
        f"[SuggestionsSection] Planning context assembled: Target count={target_count}, "
        f"is_weekend={is_weekend}, pending_yesterday={len(history_signals.get('pending_from_yesterday', []))}, "
        f"frustration={activity_signals.get('frustration', {}).get('detected')}, "
        f"learning={activity_signals.get('learning', {}).get('detected')}, "
        f"reminders={activity_signals.get('reminders', {}).get('detected')}"
    )

    # 4. Generate personalized practical suggestions via LLM
    suggestions = await asyncio.to_thread(
        generate_daily_suggestions_with_llm,
        target_count=target_count,
        user_name=user_name,
        user_profile=user_profile,
        activity_summary=activity_summary,
        now_dt=now_in_tz,
        history_signals=history_signals,
        activity_signals=activity_signals,
        chat_goals=chat_goals,
    )

    if not suggestions:
        log_error("[SuggestionsSection] Suggestion generation produced empty results. Skipping persistence.")
        return []

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Store in Vault (resetting completed list for the new set of daily suggestions)
    saved_record = await asyncio.to_thread(
        save_daily_suggestions_data,
        {
            "suggestions": suggestions,
            "date_suggestions": now_iso,
            "completed": [],
        }
    )

    log(f"[SuggestionsSection] Generated {len(suggestions)} suggestions and persisted to Vault.")

    # Broadcast over WebSocket
    try:
        await ws_manager.broadcast_daily_suggestions_update(
            "suggestions",
            {
                "status": "ready",
                "suggestions": suggestions,
                "date_suggestions": now_iso,
                "completed": [],
                "record_id": saved_record.get("id"),
            }
        )
    except Exception as e:
        log_error(f"[SuggestionsSection] Failed to broadcast suggestions update via WebSocket: {e}")

    return suggestions
