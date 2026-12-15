from __future__ import annotations

from typing import Any, Dict, List

from llm import call_llm
from vault_logger import log_error

from .session_blocks import _build_session_blocks


def _formulate_activity_response(
    user_name: str,
    user_query: str,
    time_desc: str,
    records: List[Dict[str, Any]],
    detail_level: str = "overview",
) -> str:
    """
    Formulates a factual, concise response explaining user activity using
    'activity_retrieval' work (temp 0.0) based strictly on verified records.
    Answers only what was asked with zero assumptions or hallucinations.
    Adapts structure based on detail_level:
      - 'overview': concise, high-level summary of primary activities & timeframes.
      - 'detailed': complete chronological activity timeline with all available details.
      - 'concise': direct, pinpoint factual answer addressing only the specific question.
    Budgets evidence tokens to avoid provider rate limit / 413 errors.
    """
    is_stage_or_project_query = any(k in user_query.lower() for k in ("stage", "status", "current", "latest", "now", "progress", "project", "projects"))
    max_blocks = 40 if detail_level == "detailed" else 20
    
    # Intelligently cluster continuous records into cohesive session blocks spanning the FULL timeframe
    session_blocks = _build_session_blocks(records, is_project_query=is_stage_or_project_query, max_blocks=max_blocks)

    direct_lines: List[str] = []
    evidence_items: List[str] = []

    for idx, s in enumerate(session_blocks, start=1):
        span = s["start_fmt"] if s["start_fmt"] == s["end_fmt"] else f"{s['start_fmt']} - {s['end_fmt']}"
        action_summary = "; also: ".join(s["actions"]) if s["actions"] else "Active"
        direct_lines.append(f"- **{span}** — **{s['app_name']}**: {action_summary}")
        evidence_items.append(f"{idx}. [{span}] {s['app_name']}: {action_summary}")

    direct_timeline = "\n".join(direct_lines)
    evidence_text = "\n".join(evidence_items)

    if detail_level == "detailed":
        detail_instruction = (
            "- Provide an informative, comprehensive chronological breakdown of the user's activities with specific times, application names, documents, windows, and tasks accomplished."
        )
    elif detail_level == "concise":
        detail_instruction = "- Provide a direct, pinpoint factual answer addressing only the specific question asked."
    else:
        detail_instruction = (
            "- Provide a clear, structured overview of the user's primary activities and timeframes organized chronologically (e.g. morning, afternoon, evening) highlighting key accomplishments."
        )

    prompt = f"""You are MIRA.

User Query: "{user_query}"
Time Range: {time_desc}

Verified Screen Activity Events:
{evidence_text}

Instructions:
1. Respond strictly to the user's query with a short, simple, and precise answer based solely on the verified screen activity events above.
2. Structure according to detail level ({detail_level}):
   {detail_instruction}
3. Do not include extra information, unsolicited suggestions, or unrelated commentary.
4. Strict Grounding: Rely strictly and solely on the verified screen activity events above. Never hallucinate, invent, extrapolate, or guess files, code changes, websites, meetings, timestamps, or tasks not present in the verified events.
5. Respond strictly in English.

Response:"""
    try:
        raw_ans = call_llm(prompt, work="activity_retrieval").strip()
        # Accept only if valid text and not JSON parameters or unavailable error
        if raw_ans and not raw_ans.startswith("{") and "The AI request could not be completed" not in raw_ans:
            return raw_ans
    except Exception as e:
        log_error(f"[UserActivityNode] Factual answer LLM generation failed: {e}")

    # Fallback: direct timeline from verified records
    return direct_timeline

