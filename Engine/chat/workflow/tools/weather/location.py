from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple

import requests

from config import get_user_profile
from vault_logger import log_error

from .constants import OPEN_METEO_GEOCODING_URL

logger = logging.getLogger("mira.engine.chat.workflow.weather_tool")


def geocode_location(location_name: str) -> Optional[Dict[str, Any]]:
    """
    Geocodes a location query using Open-Meteo's public geocoding API:
      https://geocoding-api.open-meteo.com/v1/search
    Returns:
      {
        'name': str,
        'admin1': str,
        'country': str,
        'display_name': str,
        'latitude': float,
        'longitude': float,
        'timezone': str,
      }
    or None if not found or on error.
    """
    if not location_name or not location_name.strip():
        return None
    clean = location_name.strip()
    candidates = [clean]
    if ',' in clean:
        candidates.append(clean.split(',')[0].strip())

    for cand in candidates:
        if not cand:
            continue
        try:
            resp = requests.get(
                OPEN_METEO_GEOCODING_URL,
                params={"name": cand, "count": 1, "language": "en", "format": "json"},
                timeout=5.0,
            )
            if resp.status_code == 200:
                results = resp.json().get("results")
                if results and len(results) > 0:
                    r = results[0]
                    name = r.get("name", cand)
                    admin1 = r.get("admin1", "")
                    country = r.get("country", "")
                    display_parts = [p for p in (name, admin1, country) if p]
                    display_name = ", ".join(display_parts) if display_parts else name
                    return {
                        "name": name,
                        "admin1": admin1,
                        "country": country,
                        "display_name": display_name,
                        "latitude": float(r.get("latitude")),
                        "longitude": float(r.get("longitude")),
                        "timezone": r.get("timezone", "auto"),
                    }
        except Exception as e:
            log_error(f"[WeatherTool] Geocoding exception for candidate '{cand}': {e}")

    # Fallback to multi-provider Location API (Photon OSM / India Post PIN / Nominatim)
    try:
        from ..location.client import search_locations

        hits = search_locations(clean, count=1)
        if hits:
            h = hits[0]
            name = h.get("city") or h.get("name") or clean
            admin1 = h.get("admin1") or ""
            country = h.get("country") or ""
            display_parts = [p for p in (name, admin1, country) if p]
            return {
                "name": name,
                "admin1": admin1,
                "country": country,
                "display_name": ", ".join(display_parts) if display_parts else (h.get("formatted_address") or name),
                "latitude": float(h.get("latitude")),
                "longitude": float(h.get("longitude")),
                "timezone": h.get("timezone") or "auto",
            }
    except Exception as e:
        logger.debug(f"[WeatherTool] Multi-provider location fallback notice for '{clean}': {e}")
    return None


def get_user_coordinates(user_profile: Optional[Dict[str, Any]] = None) -> Tuple[Optional[float], Optional[float], Dict[str, Any]]:
    """
    Retrieves user latitude and longitude from the user table in Vault using existing
    data access mechanisms:
      1. Provided user_profile dict (if latitude/longitude present)
      2. Engine config.get_user_profile() (which loads from Vault /user or config_storage)
    Returns: (latitude, longitude, profile_dict)
    """
    profile = dict(user_profile or {})

    # If profile is empty, retrieve active profile from Engine config / Vault
    if not profile:
        try:
            fresh_profile = get_user_profile()
            if fresh_profile:
                profile.update(fresh_profile)
        except Exception as e:
            log_error(f"[WeatherTool] Error fetching user profile from Vault: {e}")

    lat = profile.get("latitude")
    lon = profile.get("longitude")

    # If still not found and profile is empty, fallback to direct Vault config_storage
    if (lat is None or lon is None) and not profile:
        try:
            import sys
            from pathlib import Path
            vault_dir = Path(__file__).resolve().parents[5] / "Vault"
            if str(vault_dir) not in sys.path:
                sys.path.append(str(vault_dir))
            import config_storage
            config_storage.init_config_storage()
            u_cfg = config_storage.get_configuration("user_details")
            if isinstance(u_cfg, dict):
                profile.update(u_cfg)
                lat = profile.get("latitude")
                lon = profile.get("longitude")
        except Exception as e:
            logger.debug(f"Direct Vault config_storage location lookup failed: {e}")

    # Validate coordinate values
    try:
        lat_float = float(lat) if lat is not None and lat != "" else None
        lon_float = float(lon) if lon is not None and lon != "" else None
        if lat_float is not None and lon_float is not None:
            if -90.0 <= lat_float <= 90.0 and -180.0 <= lon_float <= 180.0:
                return lat_float, lon_float, profile
    except (ValueError, TypeError):
        pass

    return None, None, profile

