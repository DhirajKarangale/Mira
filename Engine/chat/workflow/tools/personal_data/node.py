from __future__ import annotations

from typing import Any, Dict

from vault_logger import log

from ...state import AgentState
from .client import get_user_personal_data
from .formatter import format_personal_data_response
from .parsers import infer_requested_personal_fields


def personal_data_node(state: AgentState) -> Dict[str, Any]:
    """
    LangGraph Tool Node for accessing the user's personal profile data stored in Vault.
    Checks only the fields required by the user's question (or full profile when needed)
    and never fabricates missing details.
    """
    user_query = str(state.get("user_query") or "").strip()
    tool_params = state.get("tool_parameters") or {}
    user_profile = state.get("user_profile")

    requested_fields = tool_params.get("personal_fields")
    if not requested_fields:
        requested_fields = infer_requested_personal_fields(user_query)

    log(f"[PersonalDataNode] Checking user personal data for fields={requested_fields}")

    result = get_user_personal_data(
        fields=requested_fields,
        user_profile=user_profile,
        force_refresh=not bool(user_profile),
    )

    answer = format_personal_data_response(user_query, result)

    current_outputs = dict(state.get("node_outputs") or {})
    current_outputs["personal_data"] = result
    current_outputs["personal_data_response"] = answer
    current_outputs["executed_node"] = "personal_data"

    return {
        "retrieved_context": result,
        "node_outputs": current_outputs,
        "final_response": answer,
    }
