from __future__ import annotations

"""Compatibility facade for the modularized weather tool package."""

from .tools.weather import (
    DEFAULT_FORECAST_DAYS,
    MAX_FORECAST_DAYS,
    MIN_FORECAST_DAYS,
    OPEN_METEO_FORECAST_URL,
    OPEN_METEO_GEOCODING_URL,
    WMO_WEATHER_CODES,
    fetch_open_meteo_forecast,
    format_weather_report,
    geocode_location,
    get_user_coordinates,
    get_weather_description,
    get_weather_forecast,
    parse_forecast_days_from_query,
    parse_location_from_query,
    synthesize_weather_response,
    validate_forecast_days,
    weather_forecast_node,
)

__all__ = [
    "OPEN_METEO_FORECAST_URL",
    "OPEN_METEO_GEOCODING_URL",
    "MIN_FORECAST_DAYS",
    "MAX_FORECAST_DAYS",
    "DEFAULT_FORECAST_DAYS",
    "WMO_WEATHER_CODES",
    "get_weather_description",
    "validate_forecast_days",
    "parse_forecast_days_from_query",
    "parse_location_from_query",
    "geocode_location",
    "get_user_coordinates",
    "fetch_open_meteo_forecast",
    "format_weather_report",
    "synthesize_weather_response",
    "get_weather_forecast",
    "weather_forecast_node",
]
