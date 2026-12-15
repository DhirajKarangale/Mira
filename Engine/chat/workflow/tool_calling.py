from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.tools import tool as lc_tool

from llm import call_llm
from vault_logger import log, log_error

from .location_tool import LOCATION_TOOL_SCHEMA, execute_location_script
from .personal_data_tool import (
    PERSONAL_DATA_TOOL_SCHEMA,
    execute_personal_data_script,
    infer_requested_personal_fields,
)
from .shared import format_chat_history_turns
from .tools.location.parsers import parse_location_action_from_query

logger = logging.getLogger("mira.engine.chat.workflow.tool_calling")

TOOL_SCHEMAS: List[Dict[str, Any]] = [
    PERSONAL_DATA_TOOL_SCHEMA,
    LOCATION_TOOL_SCHEMA,
]

_PERSONAL_TOOL_ALIASES = {
    "get_user_personal_data",
    "personal_data",
    "user_personal_data",
    "user_profile",
    "get_personal_data",
    "check_user_personal_data",
}

_LOCATION_TOOL_ALIASES = {
    "location_api",
    "location",
    "location_lookup",
    "geocode",
    "reverse_geocode",
    "location_tool",
}


@lc_tool("get_user_personal_data")
def get_user_personal_data_lc_tool(fields: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    Retrieves the user's verified personal details from Vault
    (user_name, email, phone_number, address, city, state, country,
    postal_code, latitude, longitude, timezone, role, notes).
    """
    return execute_personal_data_script(fields=fields, force_refresh=True)


@lc_tool("location_api")
def location_api_lc_tool(
    action: str = "search",
    query: Optional[str] = None,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    origin: Optional[str] = None,
    destination: Optional[str] = None,
    count: int = 5,
) -> Dict[str, Any]:
    """
    Queries live Location APIs (Open-Meteo Geocoding, Photon OSM, India Post PIN Code,
    OpenStreetMap Nominatim) for forward search, reverse geocoding, postal/PIN lookup,
    place timezone/elevation, distance calculation, and user location enrichment.
    """
    return execute_location_script(
        action=action,
        query=query,
        latitude=latitude,
        longitude=longitude,
        origin=origin,
        destination=destination,
        count=count,
    )


def get_langchain_tools() -> List[Any]:
    """Returns LangChain/LangGraph compatible @tool objects for MIRA tools."""
    return [get_user_personal_data_lc_tool, location_api_lc_tool]


def execute_tool_call(
    tool_name: str,
    args: Optional[Dict[str, Any]] = None,
    user_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Executes a named MIRA tool script safely and returns structured JSON output."""
    clean_name = str(tool_name or "").strip().lower()
    params = dict(args or {})

    if clean_name in _PERSONAL_TOOL_ALIASES:
        fields = params.get("fields")
        if isinstance(fields, str):
            fields = [f.strip() for f in fields.split(",") if f.strip()]
        query = params.get("query")
        return execute_personal_data_script(
            fields=fields,
            query=query,
            user_profile=user_profile,
            force_refresh=not bool(user_profile),
        )

    if clean_name in _LOCATION_TOOL_ALIASES:
        action = str(params.get("action") or "search").strip().lower()
        return execute_location_script(
            action=action,
            query=params.get("query") or params.get("location"),
            latitude=params.get("latitude") if params.get("latitude") is not None else params.get("lat"),
            longitude=params.get("longitude") if params.get("longitude") is not None else params.get("lon"),
            origin=params.get("origin"),
            destination=params.get("destination"),
            count=int(params.get("count") or 5),
            user_profile=user_profile,
        )

    return {"status": "unknown_tool", "message": f"Tool '{tool_name}' is not registered."}


def _normalize_single_call(obj: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    name = obj.get("tool") or obj.get("name") or obj.get("tool_name")
    if not name:
        return None
    clean = str(name).strip().lower()
    if clean not in _PERSONAL_TOOL_ALIASES and clean not in _LOCATION_TOOL_ALIASES:
        return None
    args = obj.get("args")
    if args is None:
        args = obj.get("arguments")
    if args is None:
        args = obj.get("parameters")
    if args is None:
        args = obj.get("input")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except Exception:
            args = {"query": args}
    if not isinstance(args, dict):
        args = {}
    return {"tool": clean, "args": args}


def parse_tool_calls_from_llm(raw_text: str) -> List[Dict[str, Any]]:
    """
    Parses JSON tool call directives emitted by an LLM while ignoring normal prose or code examples.
    """
    if not raw_text:
        return []

    cleaned = re.sub(r"```(?:json)?", "", raw_text).strip("` \n\r\t")
    if not cleaned.startswith("{") and not cleaned.startswith("["):
        return []

    try:
        parsed = json.loads(cleaned)
    except Exception:
        return []

    calls: List[Dict[str, Any]] = []
    if isinstance(parsed, dict):
        if isinstance(parsed.get("tool_calls"), list):
            for item in parsed["tool_calls"]:
                if isinstance(item, dict):
                    norm = _normalize_single_call(item)
                    if norm:
                        calls.append(norm)
        else:
            norm = _normalize_single_call(parsed)
            if norm:
                calls.append(norm)
    elif isinstance(parsed, list):
        for item in parsed:
            if isinstance(item, dict):
                norm = _normalize_single_call(item)
                if norm:
                    calls.append(norm)
    return calls


def query_needs_personal_data(query: str) -> bool:
    """Heuristically checks if a general query requires personal details beyond user_name."""
    q = (query or "").strip().lower()
    if not q:
        return False
    personal_signals = (
        r"\bmy\s+(?:email|e-mail|phone|mobile|contact|address|postal\s*code|postcode|pin\s*code|pincode|zip\s*code|zipcode|coordinates?|latitude|longitude|location|city|state|country|time\s*zone|timezone|role|notes|personal\s+(?:data|info|details)|profile|details|home)\b",
        r"\busing\s+my\s+(?:details|info|information|contact|profile|address|email|phone|name)\b",
        r"\bwith\s+my\s+(?:details|info|information|contact|profile|address|email|phone|name)\b",
        r"\bfrom\s+(?:my\s+location|my\s+city|my\s+home|where\s+i\s+live|me)\b",
        r"\b(?:my\s+local\s+time|what\s+time\s+is\s+it\s+(?:here|for\s+me))\b",
    )
    return any(re.search(pat, q) for pat in personal_signals)


def query_needs_location_api(query: str) -> bool:
    """Heuristically checks if a general query requires live Location API resolution."""
    q = (query or "").strip().lower()
    if not q:
        return False
    if re.search(r"\b(weather|forecast|temperature|rain|news|headlines)\b", q):
        return False
    loc_signals = (
        r"\b(coordinates?|lat(?:itude)?\s*(?:and|&|/)\s*lon(?:gitude)?|reverse\s+geocod|geocod)\b",
        r"\b(postal\s*code|postcode|pin\s*code|pincode|zip\s*code|zipcode)\b",
        r"\b(distance\s+(?:between|from)|how\s+far\s+(?:is|are|am\s+i))\b",
        r"\b(-?\d{1,2}\.\d{2,})\s*[,;\s]+\s*(-?\d{1,3}\.\d{2,})\b",
    )
    return any(re.search(pat, q) for pat in loc_signals)


def _looks_like_missing_access_refusal(answer: str) -> bool:
    low = (answer or "").lower()
    refusal_phrases = (
        "don't have access to your",
        "do not have access to your",
        "cannot access your personal",
        "can't access your personal",
        "no access to real-time location",
        "cannot access location api",
        "don't have your email",
        "don't have your phone",
        "don't have your address",
        "don't know your email",
        "don't know your phone",
        "don't know your address",
    )
    return any(p in low for p in refusal_phrases)


def run_llm_with_tools(
    user_query: str,
    chat_history: Optional[List[Dict[str, Any]]] = None,
    user_profile: Optional[Dict[str, Any]] = None,
    user_timezone: Optional[str] = None,
    tool_hints: Optional[Dict[str, Any]] = None,
    max_iterations: int = 3,
) -> Tuple[str, List[Dict[str, Any]]]:
    """
    Executes general LLM completion with on-demand access to `get_user_personal_data`
    and `location_api` tools.
    - Non-tool queries complete in a single LLM call (zero extra latency).
    - Tool-needing queries invoke tools (either via pre-planned hints or LLM JSON tool calls),
      observe verified JSON results, and synthesize a strictly grounded final response.
    """
    profile = dict(user_profile or {})
    user_name = profile.get("user_name") or "User"
    tz_str = str(user_timezone or profile.get("timezone") or "Asia/Kolkata")
    hints = dict(tool_hints or {})

    history_text = format_chat_history_turns(
        chat_history or [],
        user_name=user_name,
        current_query=user_query,
        limit=10,
        empty_fallback="No previous conversation in this session.",
    )

    executed_calls: List[Dict[str, Any]] = []

    # Optional pre-execution when decision_node or explicit query signals indicate clear tool need
    need_personal = bool(hints.get("needs_personal_data")) or query_needs_personal_data(user_query)
    need_location = bool(hints.get("needs_location_tool")) or query_needs_location_api(user_query)

    if need_personal:
        fields = hints.get("personal_fields") or infer_requested_personal_fields(user_query)
        res = execute_tool_call("get_user_personal_data", {"fields": fields}, user_profile=profile)
        executed_calls.append({"tool": "get_user_personal_data", "args": {"fields": fields}, "result": res})

    if need_location:
        loc_plan = hints.get("location_plan") or parse_location_action_from_query(user_query)
        res = execute_tool_call("location_api", loc_plan, user_profile=profile)
        executed_calls.append({"tool": "location_api", "args": loc_plan, "result": res})

    tools_spec_json = json.dumps(TOOL_SCHEMAS, indent=2)

    def _build_prompt(observations: List[Dict[str, Any]]) -> str:
        obs_block = ""
        if observations:
            obs_block = "\nVerified Tool Results:\n" + json.dumps(observations, indent=2, ensure_ascii=False) + "\n"

        return (
            f"You are MIRA.\n\n"
            f"Session Context:\n"
            f"- User Name: {user_name}\n"
            f"- User Timezone: {tz_str}\n\n"
            f"Available Tools:\n{tools_spec_json}\n\n"
            f"Conversation History:\n{history_text}\n"
            f"{obs_block}\n"
            f"User Query: {user_query}\n\n"
            f"Instructions:\n"
            f"1. If the Verified Tool Results above already answer the query (or if no tool is needed, such as general knowledge, coding, math, or chat), respond directly to the user with a short, simple, and precise answer in plain English.\n"
            f"2. If you STILL need user personal details (email, phone_number, address, city, state, country, postal_code, coordinates, timezone, role, notes) or live Location API data (geocoding, reverse geocoding, postal/PIN lookup, coordinates, distance) that are NOT yet in Verified Tool Results, respond ONLY with a JSON object:\n"
            f'   {{"tool": "<tool_name>", "args": {{...}}}}\n'
            f'   or multiple calls: {{"tool_calls": [{{"tool": "...", "args": {{...}}}}]}}\n'
            f"3. Never fabricate personal details, coordinates, postal codes, or API results. If a personal field is reported in `missing_fields`, state that it is not configured yet.\n"
            f"4. Respond strictly in English."
        )

    final_answer = ""
    for iteration in range(max_iterations):
        prompt = _build_prompt(executed_calls)
        raw_response = call_llm(prompt, work="general").strip()

        if (
            not raw_response
            or "The AI request could not be completed" in raw_response
            or "NO_LLM_KEYS" in raw_response
        ):
            final_answer = raw_response
            break

        tool_calls = parse_tool_calls_from_llm(raw_response)
        if tool_calls and iteration < max_iterations - 1:
            log(f"[ToolCalling] LLM invoked {len(tool_calls)} tool(s) at step {iteration + 1}: {[c['tool'] for c in tool_calls]}")
            for call_spec in tool_calls:
                res = execute_tool_call(call_spec["tool"], call_spec["args"], user_profile=profile)
                executed_calls.append(
                    {
                        "tool": call_spec["tool"],
                        "args": call_spec["args"],
                        "result": res,
                    }
                )
            continue

        # Safety net: if LLM claimed it lacks personal/location access without trying tools first
        if not executed_calls and _looks_like_missing_access_refusal(raw_response) and iteration < max_iterations - 1:
            log("[ToolCalling] Detected ungrounded refusal; executing relevant tools automatically.")
            p_res = execute_tool_call("get_user_personal_data", {"fields": ["all"]}, user_profile=profile)
            executed_calls.append({"tool": "get_user_personal_data", "args": {"fields": ["all"]}, "result": p_res})
            if query_needs_location_api(user_query) or re.search(
                r"\b(where\s+is|location|coordinates|lat|lon|postal|pin\s*code|pincode|zip\s*code|distance|how\s+far|timezone)\b",
                user_query,
                re.IGNORECASE,
            ):
                loc_plan = parse_location_action_from_query(user_query)
                l_res = execute_tool_call("location_api", loc_plan, user_profile=profile)
                executed_calls.append({"tool": "location_api", "args": loc_plan, "result": l_res})
            continue

        final_answer = raw_response
        break

    if not final_answer and executed_calls:
        last_res = executed_calls[-1]["result"]
        final_answer = json.dumps(last_res, ensure_ascii=False)

    return final_answer, executed_calls
