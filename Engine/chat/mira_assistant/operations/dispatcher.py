from __future__ import annotations

from typing import Any, Dict, List, Optional

from .api_key_ops import handle_api_key_op
from .config_ops import handle_config_op
from .daily_suggestions_ops import handle_daily_suggestions_op
from .database_ops import handle_database_op
from .telemetry_ops import handle_streams_and_services_op


def execute_mira_operation(
    category: str,
    action: str,
    query: str,
    tool_params: Optional[Dict[str, Any]] = None,
    user_profile: Optional[Dict[str, Any]] = None,
    chat_history: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Dispatches operational requests to the respective live handler."""
    if category == "DAILY_SUGGESTIONS":
        return handle_daily_suggestions_op(query, tool_params)
    elif category == "API_KEYS":
        return handle_api_key_op(query, tool_params, chat_history)
    elif category == "CONFIGURATIONS":
        return handle_config_op(query, user_profile)
    elif category == "STREAMS_AND_SERVICES":
        return handle_streams_and_services_op(query)
    elif category == "DATABASES":
        return handle_database_op(query)
    return "Operation completed."