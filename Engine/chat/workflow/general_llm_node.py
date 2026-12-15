from __future__ import annotations

import logging
from typing import Any, Dict

from vault_logger import log, log_error

from .shared import format_user_location
from .state import AgentState
from .timezone_helper import resolve_user_timezone
from .tool_calling import run_llm_with_tools

logger = logging.getLogger("mira.engine.chat.workflow.general_llm")


def general_llm_node(state: AgentState) -> Dict[str, Any]:
    """
    Step 3: General LLM Node.
    Executes general-purpose LLM completions with on-demand access to:
      - User Personal Data Tool (`get_user_personal_data`) when personal context is needed
      - Location API Tool (`location_api`) when geocoding, reverse geocoding, postal/PIN lookup,
        or distance calculations are needed.
    Answers strictly what the user asked in English with factual accuracy.
    """
    user_query = state.get("user_query", "").strip()
    chat_history = state.get("chat_history", [])
    user_profile = state.get("user_profile", {}) or {}
    user_name = user_profile.get("user_name", "User")
    user_tz = state.get("user_timezone") or str(resolve_user_timezone(user_profile))
    location_str = format_user_location(user_profile, default="Unknown")
    tool_params = state.get("tool_parameters") or {}

    log(f"[GeneralLLMNode] Generating general response for user '{user_name}' (location: {location_str})")

    executed_tools = []
    try:
        answer, executed_tools = run_llm_with_tools(
            user_query=user_query,
            chat_history=chat_history,
            user_profile=user_profile,
            user_timezone=user_tz,
            tool_hints=tool_params,
        )
        answer = (answer or "").strip()
    except Exception as e:
        log_error(f"[GeneralLLMNode] General LLM call failed: {e}")
        answer = (
            f"I apologize, {user_name}, but I encountered a momentary hiccup connecting to the AI provider. "
            "Please check your API key configuration in Configurations > AI Config."
        )

    current_outputs = dict(state.get("node_outputs") or {})
    current_outputs["general_llm_response"] = answer
    if executed_tools:
        current_outputs["tool_calls"] = executed_tools
    current_outputs["executed_node"] = "general_llm"

    return {
        "node_outputs": current_outputs,
        "final_response": answer,
    }
