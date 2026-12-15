from __future__ import annotations

from typing import Any, Dict

from vault_logger import log

from ...state import AgentState
from .client import execute_location_tool
from .formatter import synthesize_location_response
from .parsers import parse_location_action_from_query


def location_node(state: AgentState) -> Dict[str, Any]:
    """
    LangGraph Tool Node for Location APIs (Open-Meteo Geocoding, Photon OSM,
    India Post PIN Code API, OpenStreetMap Nominatim, and distance/timezone lookups).
    """
    user_query = str(state.get("user_query") or "").strip()
    tool_params = state.get("tool_parameters") or {}
    user_profile = state.get("user_profile") or {}

    loc_plan = tool_params.get("location_plan")
    if not isinstance(loc_plan, dict) or not loc_plan.get("action"):
        loc_plan = parse_location_action_from_query(user_query)

    action = str(loc_plan.get("action") or "search").strip().lower()
    query = loc_plan.get("query") or tool_params.get("location")
    latitude = loc_plan.get("latitude")
    longitude = loc_plan.get("longitude")
    origin = loc_plan.get("origin")
    destination = loc_plan.get("destination")

    log(f"[LocationNode] Running Location API tool: action='{action}', plan={loc_plan}")

    result = execute_location_tool(
        action=action,
        query=query,
        latitude=latitude,
        longitude=longitude,
        origin=origin,
        destination=destination,
        count=5,
        user_profile=user_profile,
    )

    answer = synthesize_location_response(user_query, result)

    current_outputs = dict(state.get("node_outputs") or {})
    current_outputs["location_data"] = result
    current_outputs["location_response"] = answer
    current_outputs["executed_node"] = "location"

    return {
        "retrieved_context": result,
        "node_outputs": current_outputs,
        "final_response": answer,
    }
