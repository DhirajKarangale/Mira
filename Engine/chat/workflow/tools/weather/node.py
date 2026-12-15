from __future__ import annotations

from typing import Any, Dict, Optional

from vault_logger import log, log_error

from ...state import AgentState
from .client import fetch_open_meteo_forecast
from .constants import DEFAULT_FORECAST_DAYS
from .formatter import format_weather_report
from .location import geocode_location, get_user_coordinates
from .parsers import parse_forecast_days_from_query, parse_location_from_query, validate_forecast_days
from .synthesizer import synthesize_weather_response


def get_weather_forecast(
    forecast_days: int = DEFAULT_FORECAST_DAYS,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    location_query: Optional[str] = None,
    user_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Main Weather Tool function:
    1. Validates requested number of forecast days (clamps to 1-16).
    2. Resolves coordinates:
       - If latitude and longitude provided, uses them directly.
       - Else if location_query provided, geocodes via Open-Meteo geocoding API.
       - Else retrieves user coordinates from Vault profile.
    3. Calls Open-Meteo Forecast API with coordinates, duration, and timezone.
    4. Returns structured weather data and formatted report.
    """
    clamped_days = validate_forecast_days(forecast_days)
    prof = dict(user_profile or {})
    lat = latitude
    lon = longitude
    tz = "auto"
    location_display: Optional[str] = None

    # Case A: Explicit coordinates supplied
    if lat is not None and lon is not None:
        location_display = prof.get("city") or f"Coordinates ({lat}, {lon})"
    # Case B: Ad-hoc location query provided (e.g. 'Pune, Maharashtra')
    elif location_query and location_query.strip():
        clean_loc = location_query.strip()
        geocoded = geocode_location(clean_loc)
        if geocoded:
            lat = geocoded["latitude"]
            lon = geocoded["longitude"]
            tz = geocoded.get("timezone", "auto")
            location_display = geocoded["display_name"]
            prof["city"] = geocoded.get("name")
            prof["state"] = geocoded.get("admin1")
            prof["country"] = geocoded.get("country")
        else:
            msg = f"I couldn't find a location matching '{clean_loc}'. Please check the spelling or specify a nearby city."
            log_error(f"[WeatherTool] Geocoding failed for requested location: '{clean_loc}'")
            return {
                "status": "location_not_found",
                "message": msg,
                "structured_data": None,
                "summary_text": msg,
            }
    # Case C: Fallback to user profile in Vault
    else:
        lat, lon, prof = get_user_coordinates(prof)
        if lat is None or lon is None:
            user_name = prof.get("user_name", "there")
            city_hint = prof.get("city")
            loc_str = f" for '{city_hint}'" if city_hint else ""
            msg = (
                f"Location coordinates are not configured in your profile{loc_str}. "
                "Please specify a city (e.g. 'weather in Pune') or update your location in Settings."
            )
            log_error(f"[WeatherTool] Missing location coordinates in Vault for user '{user_name}'")
            return {
                "status": "missing_location",
                "message": msg,
                "structured_data": None,
                "summary_text": msg,
            }
        loc_parts = [prof.get("city"), prof.get("state"), prof.get("country")]
        location_display = ", ".join([str(p).strip() for p in loc_parts if p and str(p).strip()])

    # Query Open-Meteo API
    raw_api = fetch_open_meteo_forecast(
        latitude=lat,
        longitude=lon,
        forecast_days=clamped_days,
        timezone=tz,
    )

    if raw_api.get("error"):
        error_msg = raw_api.get("message", "Unable to retrieve weather forecast from Open-Meteo.")
        return {
            "status": "api_error",
            "message": error_msg,
            "structured_data": None,
            "summary_text": f"Weather forecast could not be retrieved at this time: {error_msg}",
        }

    structured, text = format_weather_report(
        raw_api,
        prof,
        clamped_days,
        custom_location_name=location_display,
    )

    return {
        "status": "success",
        "structured_data": structured,
        "summary_text": text,
        "forecast_days": clamped_days,
        "location_name": location_display or structured.get("location", {}).get("name") or "your location",
    }


def weather_forecast_node(state: AgentState) -> Dict[str, Any]:
    """
    Step 3 (Tool Node): Dynamic Weather Forecast LangGraph Node.
    Invoked when Decision Node routes to 'weather'.
    Extracts location and forecast days from query or parameters,
    fetches live forecast from Open-Meteo, synthesizes a concise, to-the-point
    response using LLM, and populates state.
    """
    user_query = state.get("user_query", "").strip()
    tool_params = state.get("tool_parameters") or {}
    user_profile = state.get("user_profile") or {}

    # 1. Extract location
    explicit_location = tool_params.get("location") or parse_location_from_query(user_query)

    # 2. Extract or infer requested forecast days
    requested_days = tool_params.get("forecast_days")
    if requested_days is None:
        requested_days = parse_forecast_days_from_query(user_query, DEFAULT_FORECAST_DAYS)
    else:
        requested_days = validate_forecast_days(requested_days, DEFAULT_FORECAST_DAYS)

    log(f"[WeatherForecastNode] Executing weather tool: query='{user_query}', loc='{explicit_location}', days={requested_days}")

    result = get_weather_forecast(
        forecast_days=requested_days,
        location_query=explicit_location,
        user_profile=user_profile,
    )

    status = result.get("status")
    if status != "success" or not result.get("structured_data"):
        msg = result.get("summary_text") or result.get("message") or "Weather data is currently unavailable."
        current_outputs = dict(state.get("node_outputs") or {})
        current_outputs["weather_response"] = msg
        current_outputs["weather_data"] = None
        current_outputs["executed_node"] = "weather"
        return {
            "node_outputs": current_outputs,
            "final_response": msg,
        }

    structured = result["structured_data"]
    loc_display = result.get("location_name") or structured.get("location", {}).get("name") or explicit_location or "your area"

    # Synthesize concise, natural response answering ONLY what was asked
    final_answer = synthesize_weather_response(user_query, structured, loc_display)

    current_outputs = dict(state.get("node_outputs") or {})
    current_outputs["weather_response"] = final_answer
    current_outputs["weather_data"] = structured
    current_outputs["executed_node"] = "weather"

    return {
        "node_outputs": current_outputs,
        "final_response": final_answer,
    }
