from __future__ import annotations

import logging
import re
from typing import Any, Dict, Optional

from .common import _run_coroutine_safely

logger = logging.getLogger("mira.engine.chat.mira_assistant.operations")


def handle_daily_suggestions_op(query: str, tool_params: Optional[Dict[str, Any]] = None) -> str:
    """
    Executes Daily Suggestions queries and updates:
      - View / Fetch today's or latest suggestions with completion checklist
      - Force refresh / regenerate suggestions
      - Mark suggestion complete or incomplete by index
      - View historical or previous suggestions
    """
    q = query.strip().lower()
    from Engine.daily_suggestions.vault_client import (
        fetch_today_daily_suggestions,
        fetch_latest_daily_suggestions,
        fetch_previous_daily_suggestions,
        fetch_daily_suggestions_history,
        save_suggestion_completion,
    )

    # 1. Check for complete / uncomplete toggle action
    complete_match = re.search(r'\b(mark|set|toggle)?\s*(?:daily\s+)?suggestion\s*#?(\d+)\s*(?:as\s+)?(complete|completed|done|finished|incomplete|undone|uncompleted)\b', q)
    if not complete_match:
        complete_match = re.search(r'\b(complete|finish|unmark)\s*(?:daily\s+)?suggestion\s*#?(\d+)\b', q)

    if complete_match:
        if len(complete_match.groups()) == 3 and complete_match.group(3):
            idx_str = complete_match.group(2)
            state_str = complete_match.group(3).lower()
            is_completed = state_str in ("complete", "completed", "done", "finished")
        else:
            action_word = complete_match.group(1).lower()
            idx_str = complete_match.group(2)
            is_completed = action_word != "unmark"

        try:
            user_idx = int(idx_str)
            zero_based_idx = user_idx - 1 if user_idx >= 1 else user_idx
        except ValueError:
            zero_based_idx = 0

        res = save_suggestion_completion(index=zero_based_idx, completed=is_completed)
        status_word = "completed" if is_completed else "marked as pending"

        # Fetch fresh record to display updated checklist
        rec = fetch_today_daily_suggestions() or fetch_latest_daily_suggestions() or {}
        suggestions = rec.get("suggestions") or []
        completed_indices = set(rec.get("completed") or [])

        lines = [
            f"✅ **Daily Suggestion #{zero_based_idx + 1} {status_word}!**",
            "",
            "### 📋 Updated Suggestions Checklist:",
        ]
        if suggestions:
            for i, text in enumerate(suggestions, start=1):
                box = "[x]" if (i - 1) in completed_indices else "[ ]"
                lines.append(f"- {box} **{i}.** {text}")
        else:
            lines.append(f"- Status updated in Vault (Record #{rec.get('id', 'N/A')}).")

        return "\n".join(lines)

    # 2. Check for refresh / regenerate action
    if any(w in q for w in ("refresh", "regenerate", "re-generate", "generate today", "update suggestions")):
        from Engine.daily_suggestions.suggestions_section import refresh_suggestions
        try:
            new_suggestions = _run_coroutine_safely(refresh_suggestions(force=True, force_regenerate=True))
            rec = fetch_today_daily_suggestions() or fetch_latest_daily_suggestions() or {}
            completed_indices = set(rec.get("completed") or [])

            lines = [
                "🔄 **Daily Suggestions Successfully Refreshed & Generated!**",
                "",
                "### 📋 Today's Continuity & Action Items:",
            ]
            if new_suggestions:
                for i, text in enumerate(new_suggestions, start=1):
                    box = "[x]" if (i - 1) in completed_indices else "[ ]"
                    lines.append(f"- {box} **{i}.** {text}")
            else:
                lines.append("- *No action items were synthesized. Check back after your next work session!*")

            # Add weather & news highlights only if explicitly requested in query
            if any(w in q for w in ("weather", "briefing", "full")):
                weather = rec.get("weather") or {}
                curr = weather.get("current") or {}
                loc = weather.get("location") or {}
                if curr:
                    lines.append("")
                    lines.append(f"🌤️ **Weather**: {curr.get('condition', 'N/A')}, {curr.get('temperature_celsius', 'N/A')}°C ({loc.get('name', 'Local')})")

            return "\n".join(lines)
        except Exception as e:
            logger.error(f"[Operations] Error refreshing suggestions: {e}")
            return f"⚠️ Encountered an issue refreshing daily suggestions: {e}. Please ensure your AI keys are active."

    # 3. Check for previous / history suggestions
    if any(w in q for w in ("previous", "yesterday", "past", "history", "earlier")):
        history_records = fetch_daily_suggestions_history(days=7)
        if not history_records:
            return "No previous daily suggestions history found in Vault storage."

        lines = ["### 📅 Past Daily Suggestions History:"]
        for entry in history_records[:5]:
            d_str = entry.get("date_suggestions") or entry.get("date_weather") or f"Record #{entry.get('id')}"
            items = entry.get("suggestions") or []
            comp = set(entry.get("completed") or [])
            lines.append(f"\n**{d_str}**:")
            if items:
                for idx, item in enumerate(items, start=1):
                    box = "[x]" if (idx - 1) in comp else "[ ]"
                    lines.append(f"  - {box} {item}")
            else:
                lines.append("  - *No specific items recorded.*")

        return "\n".join(lines)

    # 4. Default: Fetch today's suggestions or latest suggestions
    rec = fetch_today_daily_suggestions()
    is_today = True
    if not rec or not rec.get("suggestions"):
        rec = fetch_latest_daily_suggestions()
        is_today = False

    if not rec or not rec.get("suggestions"):
        return (
            "📋 **Daily Suggestions**: No suggestions have been generated for today yet.\n\n"
            "You can say **\"Refresh daily suggestions\"** to synthesize today's agenda, tasks, and weather briefing."
        )

    suggestions = rec.get("suggestions") or []
    completed_indices = set(rec.get("completed") or [])
    date_label = rec.get("date_suggestions") or ("Today" if is_today else "Latest Available")

    lines = [
        f"### 📋 Daily Suggestions ({date_label})",
        "",
        "**Prioritized Tasks & Project Continuity:**",
    ]
    for idx, text in enumerate(suggestions, start=1):
        box = "[x]" if (idx - 1) in completed_indices else "[ ]"
        lines.append(f"- {box} **{idx}.** {text}")

    # Append localized weather briefing or news headlines only if specifically requested
    is_briefing_requested = any(w in q for w in ("briefing", "weather", "news", "headline", "headlines", "full"))
    if is_briefing_requested:
        weather = rec.get("weather") or {}
        curr = weather.get("current") or {}
        loc = weather.get("location") or {}
        if curr and not any(w in q for w in ("news", "headline", "headlines")):
            lines.append("")
            lines.append(
                f"🌤️ **Weather**: {curr.get('condition', 'Current')} | "
                f"Temp: **{curr.get('temperature_celsius', 'N/A')}°C** (feels like {curr.get('apparent_temperature_celsius', 'N/A')}°C) | "
                f"Humidity: {curr.get('relative_humidity_percent', 'N/A')}% | "
                f"Location: {loc.get('name', 'Detected Area')}"
            )

        news_items = rec.get("news") or []
        if news_items and not any(w in q for w in ("weather",)):
            lines.append("")
            lines.append("📰 **Top Briefing Headlines**:")
            for item in news_items[:3]:
                title = item.get("title", "")
                source = item.get("source", "News")
                lines.append(f"- **{source}**: {title}")

    return "\n".join(lines)

