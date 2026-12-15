from __future__ import annotations

"""
Standalone script and workflow facade for MIRA Location APIs:
  - Open-Meteo Geocoding API
  - Photon OSM Forward & Reverse Geocoding
  - India Post PIN Code API
  - OpenStreetMap Nominatim Forward & Reverse Geocoding
  - Great-circle distance & bearing (with optional Vault user profile location)

CLI examples:
  python Engine/chat/workflow/location_tool.py --action search --query "Pune, Maharashtra"
  python Engine/chat/workflow/location_tool.py --action postal_lookup --query "411057"
  python Engine/chat/workflow/location_tool.py --action reverse_geocode --lat 18.5204 --lon 73.8567
  python Engine/chat/workflow/location_tool.py --action distance --origin "Pune" --destination "Mumbai"
"""

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, Optional

_ENGINE_DIR = Path(__file__).resolve().parents[2]
_REPO_ROOT = _ENGINE_DIR.parent
for _p in (_ENGINE_DIR, _REPO_ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from chat.workflow.tools.location import (  # noqa: E402
    INDIA_POST_PIN_URL,
    NOMINATIM_REVERSE_URL,
    NOMINATIM_SEARCH_URL,
    OPEN_METEO_GEOCODING_URL,
    PHOTON_REVERSE_URL,
    PHOTON_SEARCH_URL,
    calculate_distance,
    clean_admin_name,
    compass_bearing,
    deduplicate_geocoding_results,
    execute_location_tool,
    format_coordinates,
    format_geocoding_address,
    get_spelling_variants,
    haversine_distance_km,
    is_location_api_query,
    is_postal_code_string,
    location_node,
    parse_location_action_from_query,
    resolve_city_from_geocoding,
    reverse_geocode,
    search_locations,
    synthesize_location_response,
)

LOCATION_TOOL_SCHEMA: Dict[str, Any] = {
    "name": "location_api",
    "description": (
        "Queries live Location APIs (Open-Meteo Geocoding, Photon OSM, India Post PIN Code API, "
        "OpenStreetMap Nominatim) to search places, retrieve coordinates/timezones/elevations, "
        "look up postal/PIN codes, reverse-geocode latitude/longitude into addresses, calculate "
        "distance between places (including 'my location'), or enrich the user's saved location."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["search", "reverse_geocode", "postal_lookup", "distance", "timezone", "user_location"],
                "description": "Location operation to perform.",
            },
            "query": {
                "type": "string",
                "description": "Place name, city, locality, address, or postal/PIN code (for search, postal_lookup, timezone).",
            },
            "latitude": {"type": "number", "description": "Latitude for reverse_geocode."},
            "longitude": {"type": "number", "description": "Longitude for reverse_geocode."},
            "origin": {
                "type": "string",
                "description": "Starting city/place or 'my location' (for distance).",
            },
            "destination": {
                "type": "string",
                "description": "Target city/place (for distance).",
            },
            "count": {
                "type": "integer",
                "description": "Max results for search (default 5).",
            },
        },
        "required": ["action"],
    },
}


def execute_location_script(
    action: str = "search",
    query: Optional[str] = None,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    origin: Optional[str] = None,
    destination: Optional[str] = None,
    count: int = 5,
    user_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Direct programmatic entrypoint for LLM tool calls and standalone scripts."""
    return execute_location_tool(
        action=action,
        query=query,
        latitude=latitude,
        longitude=longitude,
        origin=origin,
        destination=destination,
        count=count,
        user_profile=user_profile,
    )


def _main() -> int:
    parser = argparse.ArgumentParser(description="Execute MIRA Location API lookup.")
    parser.add_argument(
        "--action",
        default="search",
        choices=["search", "reverse_geocode", "postal_lookup", "distance", "timezone", "user_location"],
    )
    parser.add_argument("--query", type=str, help="Location name or postal/PIN code")
    parser.add_argument("--lat", type=float, help="Latitude for reverse_geocode")
    parser.add_argument("--lon", type=float, help="Longitude for reverse_geocode")
    parser.add_argument("--origin", type=str, help="Origin location for distance")
    parser.add_argument("--destination", type=str, help="Destination location for distance")
    parser.add_argument("--count", type=int, default=5, help="Max results for search")
    args = parser.parse_args()

    result = execute_location_script(
        action=args.action,
        query=args.query,
        latitude=args.lat,
        longitude=args.lon,
        origin=args.origin,
        destination=args.destination,
        count=args.count,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


__all__ = [
    "OPEN_METEO_GEOCODING_URL",
    "PHOTON_SEARCH_URL",
    "PHOTON_REVERSE_URL",
    "NOMINATIM_SEARCH_URL",
    "NOMINATIM_REVERSE_URL",
    "INDIA_POST_PIN_URL",
    "LOCATION_TOOL_SCHEMA",
    "clean_admin_name",
    "is_postal_code_string",
    "resolve_city_from_geocoding",
    "get_spelling_variants",
    "format_geocoding_address",
    "format_coordinates",
    "deduplicate_geocoding_results",
    "haversine_distance_km",
    "compass_bearing",
    "parse_location_action_from_query",
    "is_location_api_query",
    "search_locations",
    "reverse_geocode",
    "calculate_distance",
    "execute_location_tool",
    "execute_location_script",
    "synthesize_location_response",
    "location_node",
]

if __name__ == "__main__":
    raise SystemExit(_main())
