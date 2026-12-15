from __future__ import annotations

from typing import Any, Dict

import requests

from vault_logger import log, log_error

from .constants import DEFAULT_FORECAST_DAYS, OPEN_METEO_FORECAST_URL
from .parsers import validate_forecast_days


def fetch_open_meteo_forecast(
    latitude: float,
    longitude: float,
    forecast_days: int = DEFAULT_FORECAST_DAYS,
    timezone: str = "auto",
) -> Dict[str, Any]:
    """
    Calls Open-Meteo Forecast API:
      https://api.open-meteo.com/v1/forecast
    Dynamically provides coordinates, forecast duration (1-16), and timezone=auto.
    Retrieves current weather, hourly forecasts, and daily forecasts.
    """
    clamped_days = validate_forecast_days(forecast_days)
    params = {
        "latitude": round(latitude, 4),
        "longitude": round(longitude, 4),
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,rain,snowfall,weather_code,wind_speed_10m",
        "hourly": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation_probability,precipitation,rain,snowfall,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,apparent_temperature_max,apparent_temperature_min,precipitation_sum,rain_sum,snowfall_sum,precipitation_probability_max,wind_speed_10m_max",
        "forecast_days": clamped_days,
        "timezone": timezone or "auto",
    }

    log(f"[WeatherTool] Querying Open-Meteo API: lat={params['latitude']}, lon={params['longitude']}, days={clamped_days}, tz={params['timezone']}")

    max_attempts = 2
    for attempt in range(1, max_attempts + 1):
        try:
            response = requests.get(OPEN_METEO_FORECAST_URL, params=params, timeout=5.0)
            if response.status_code == 200:
                return response.json()
            if response.status_code in (429, 503) and attempt < max_attempts:
                import time
                time.sleep(0.5)
                continue
            log_error(f"[WeatherTool] Open-Meteo API HTTP error {response.status_code}: {response.text}")
            return {
                "error": True,
                "status_code": response.status_code,
                "message": f"Open-Meteo API returned status code {response.status_code}",
            }
        except requests.exceptions.Timeout:
            if attempt < max_attempts:
                import time
                time.sleep(0.5)
                continue
            log_error("[WeatherTool] Open-Meteo API connection timed out.")
            return {
                "error": True,
                "status_code": 408,
                "message": "Weather forecast service request timed out.",
            }
        except Exception as e:
            log_error(f"[WeatherTool] Open-Meteo API request exception: {e}")
            return {
                "error": True,
                "status_code": 500,
                "message": f"Failed to retrieve weather data: {str(e)}",
            }

