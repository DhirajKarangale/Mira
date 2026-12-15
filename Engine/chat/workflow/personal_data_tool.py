from __future__ import annotations

"""
Standalone script and workflow facade for checking user personal data stored in Vault.
Can be imported as a LangGraph node / Python tool or executed via CLI:
  python Engine/chat/workflow/personal_data_tool.py --fields email phone_number
  python Engine/chat/workflow/personal_data_tool.py --query "what is my postal code"
"""

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

_ENGINE_DIR = Path(__file__).resolve().parents[2]
_REPO_ROOT = _ENGINE_DIR.parent
for _p in (_ENGINE_DIR, _REPO_ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from chat.workflow.tools.personal_data import (  # noqa: E402
    FIELD_ALIASES,
    fetch_fresh_user_profile,
    format_personal_data_response,
    get_user_personal_data,
    infer_requested_personal_fields,
    is_personal_data_query,
    normalize_requested_fields,
    personal_data_node,
)

PERSONAL_DATA_TOOL_SCHEMA: Dict[str, Any] = {
    "name": "get_user_personal_data",
    "description": (
        "Retrieves the user's verified personal details from MIRA's encrypted Vault "
        "(name, email, phone_number, address, city, state, country, postal_code, "
        "latitude, longitude, timezone, role, notes). Call this whenever a question "
        "needs personal user details that are not already confirmed."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "fields": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Optional list of specific fields needed, e.g. ['email', 'phone_number'], "
                    "['address', 'postal_code'], ['latitude', 'longitude'], or ['all']."
                ),
            }
        },
    },
}


def execute_personal_data_script(
    fields: Optional[List[str]] = None,
    query: Optional[str] = None,
    user_profile: Optional[Dict[str, Any]] = None,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Direct programmatic entrypoint for LLM tool calls and scripts."""
    target_fields = fields
    if not target_fields and query:
        target_fields = infer_requested_personal_fields(query)
    return get_user_personal_data(
        fields=target_fields,
        user_profile=user_profile,
        force_refresh=force_refresh,
    )


def _main() -> int:
    parser = argparse.ArgumentParser(description="Query MIRA user personal data from Vault.")
    parser.add_argument("--fields", nargs="*", help="Specific fields to retrieve (e.g. email phone_number city)")
    parser.add_argument("--query", type=str, help="Natural language query to infer needed fields")
    parser.add_argument("--refresh", action="store_true", help="Force refresh from Vault")
    args = parser.parse_args()

    result = execute_personal_data_script(
        fields=args.fields,
        query=args.query,
        force_refresh=args.refresh or True,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


__all__ = [
    "FIELD_ALIASES",
    "PERSONAL_DATA_TOOL_SCHEMA",
    "fetch_fresh_user_profile",
    "get_user_personal_data",
    "normalize_requested_fields",
    "format_personal_data_response",
    "personal_data_node",
    "infer_requested_personal_fields",
    "is_personal_data_query",
    "execute_personal_data_script",
]

if __name__ == "__main__":
    raise SystemExit(_main())
