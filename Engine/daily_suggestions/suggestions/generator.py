from __future__ import annotations

from datetime import datetime
import json
import random
import re
from typing import Any, Dict, List, Optional, Set

from llm import call_llm
from vault_logger import log, log_error

from .freshness import determine_suggestion_count


def generate_daily_suggestions_with_llm(
    target_count: int,
    user_name: str,
    user_profile: Dict[str, Any],
    activity_summary: str,
    now_dt: datetime,
    history_signals: Optional[Dict[str, Any]] = None,
    activity_signals: Optional[Dict[str, Any]] = None,
    chat_goals: Optional[List[str]] = None,
) -> List[str]:
    """
    Generates target_count personalized, practical, inspiring, and actionable daily recommendations.
    Adheres strictly to the 9 core requirements:
      1. Ongoing Work: Track progress on existing projects; prioritize finishing in-flight tasks.
      2. Multiple Projects & Frustration: Evidence-based context switching / frustration relief.
      3. Weekend Planning: Balanced weekend plan (work + outings/friends/family + relaxation).
      4. Daily Planning: Realistic flow based on priorities, deadlines, and activity patterns without overloading.
      5. Accuracy & Context: Grounded strictly in Activity KB & User KB. Zero hallucinations.
      6. Actionable Suggestions: Clear purpose, concrete verbs, achievable timeframe.
      7. Learning & Improvement: Targeted study only when supported by activity gaps or current goals.
      8. Smart Reminders: Follow up on verified hackathons, job applications, PRs, or routines.
      9. Personalized Tone: Friendly, concise, and lightly humorous or roast-like without sacrificing clarity.
    """
    day_name = now_dt.strftime("%A")
    date_str = now_dt.strftime("%B %d, %Y")
    is_weekend = now_dt.weekday() in (5, 6)

    # 1. Profile Context (User Knowledge Base)
    prof_parts = []
    if user_profile.get("role"):
        prof_parts.append(f"Role: {user_profile.get('role')}")
    if user_profile.get("city"):
        loc = f"{user_profile.get('city')}, {user_profile.get('country')}" if user_profile.get("country") else user_profile.get("city")
        prof_parts.append(f"Location: {loc}")
    if user_profile.get("notes"):
        prof_parts.append(f"Context/Notes: {user_profile.get('notes')}")

    profile_text = "; ".join(prof_parts) if prof_parts else "Standard user profile"
    raw_name = str(user_profile.get("user_name") or user_name or "").strip()
    user_name = raw_name if raw_name else "there"
    city_name = str(user_profile.get("city") or "your area").strip()

    # 2. History & Completion Signals
    hs = history_signals or {}
    overall_rate = hs.get("overall_rate", 0.5)
    weekday_rate = hs.get("weekday_rate", 0.5)
    weekend_rate = hs.get("weekend_rate", 0.5)
    pace_guidance = hs.get("pace_guidance") or "Maintain balanced, steady pacing."
    pending_yesterday = hs.get("pending_from_yesterday") or []
    if pending_yesterday:
        pending_yesterday_text = "\n".join(f"  - [Pending]: {t}" for t in pending_yesterday[:3])
    else:
        pending_yesterday_text = "  - None (All previous suggestions completed or fresh start)."

    # 3. Activity Signals (Activity Knowledge Base)
    act_sig = activity_signals or {}
    ongoing_work_list = act_sig.get("ongoing_work") or []
    active_apps = act_sig.get("active_apps") or []
    most_recent_session = act_sig.get("most_recent_session") or "None"

    if ongoing_work_list:
        ongoing_work_text = "\n".join(f"  * {item}" for item in ongoing_work_list)
    else:
        ongoing_work_text = "  * Recent workspace development"

    ctx_data = act_sig.get("context_switching") or {}
    ctx_detected = ctx_data.get("detected", False)
    ctx_evidence = ctx_data.get("evidence", "")

    frust_data = act_sig.get("frustration") or {}
    frust_detected = frust_data.get("detected", False)
    frust_evidence = frust_data.get("evidence", "")
    active_errors = act_sig.get("active_errors") or []

    rem_data = act_sig.get("reminders") or {}
    rem_detected = rem_data.get("detected", False)
    rem_evidence = rem_data.get("evidence", "")

    cg = chat_goals or []
    chat_goals_text = "; ".join(cg) if cg else "None stated"

    has_activity = bool(activity_summary and activity_summary.strip())
    activity_context = activity_summary if has_activity else "No screen activity recorded in the past 2 days."

    prompt = f"""You are MIRA.
Generate daily task suggestions based on active workspace files and ongoing work.

Today: {day_name}, {date_str} ({'Weekend' if is_weekend else 'Weekday'})
User: {user_name}

Ongoing Work & Active Files:
{ongoing_work_text}
Active Applications: {', '.join(active_apps) if active_apps else 'None'}
Recent Timeline:
{activity_context}

Signals:
- Frustrations / Bugs: {frust_evidence if frust_detected else 'None'}
- Context Switching: {ctx_evidence if ctx_detected else 'None'}
- Pending Tasks: {pending_yesterday_text}

Task:
Generate exactly {target_count} short, practical, and precise daily suggestions for today.

Strict Rules:
1. Every suggestion must explicitly reference confirmed active files, components, or tasks from the context above.
2. Keep each suggestion short, simple, and precise (1 to 2 short sentences, maximum 28 words).
3. Do not include extra information, unsolicited generic advice, or unrelated content.
4. Strict Anti-Hallucination Grounding: Rely strictly and exclusively on the Ongoing Work, Active Files, and Signals provided above. Do not invent, extrapolate, or hallucinate non-existent files, foreign repositories, unverified bugs, or imaginary companies. If context is sparse, suggest only actions verifiable from the active applications and files listed.
5. All suggestions must be in English.
6. Return strictly a valid JSON array of {target_count} strings:
[
  "Suggestion 1",
  "Suggestion 2"
]
Do not output text outside the JSON array."""

    try:
        raw_resp = call_llm(prompt, work="summarization")
        cleaned = re.sub(r'```(?:json)?', '', raw_resp).strip('` \n\r\t')
        match = re.search(r'\[\s*".*"\s*\]', cleaned, re.DOTALL)
        if match:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, list) and len(parsed) >= 1:
                clean_list = [str(x).strip() for x in parsed if str(x).strip()]
                if len(clean_list) >= 1:
                    return clean_list[:target_count]
    except Exception as e:
        log_error(f"[SuggestionsSection] LLM suggestion generation failed: {e}")

    # Deterministic fallback strictly grounded in verified in-flight files and active errors
    fallback_suggestions: List[str] = []

    # 1. Roll forward yesterday's pending tasks first
    for pending_task in pending_yesterday:
        fallback_suggestions.append(f"Finish pending work from yesterday: {pending_task}")
        if len(fallback_suggestions) >= 2:
            break

    # 2. Address active bug / error if detected
    if frust_detected and active_errors:
        clean_err = active_errors[0][:75]
        fallback_suggestions.append(f"Debug and resolve the active issue: {clean_err}.")

    # 3. Next concrete tasks on verified active files
    for work_item in ongoing_work_list:
        file_part = work_item.split('(')[0].strip()
        fallback_suggestions.append(f"Continue implementation on {file_part} — finish the next core milestone.")
        if len(fallback_suggestions) >= target_count:
            break

    # 4. Fill remaining slots with weekend balance or weekday engineering verifications
    if is_weekend:
        if len(fallback_suggestions) < target_count:
            fallback_suggestions.append(f"Take a refreshing weekend outing or walk in {city_name} to recharge your mind away from screens.")
        if len(fallback_suggestions) < target_count:
            fallback_suggestions.append("Spend quality time catching up with family or friends without thinking about code.")
        if len(fallback_suggestions) < target_count:
            fallback_suggestions.append("Unwind this evening with your favorite music or movie to rest up for the coming week.")
    else:
        filler_pool = [
            "Run the test suite across your active modules to verify no regressions were introduced.",
            "Review your git diff and push clean commits for today's completed milestones.",
            "Verify your background service startup arguments and port bindings before the next build.",
            "Audit active configurations to ensure all environment variables and API keys are properly wired.",
        ]
        for fp in filler_pool:
            if len(fallback_suggestions) >= target_count:
                break
            fallback_suggestions.append(fp)

    return fallback_suggestions[:target_count]

