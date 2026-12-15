from __future__ import annotations

from typing import Dict

OPEN_METEO_GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
PHOTON_SEARCH_URL = "https://photon.komoot.io/api/"
PHOTON_REVERSE_URL = "https://photon.komoot.io/reverse"
NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"
INDIA_POST_PIN_URL = "https://api.postalpincode.in/pincode/{pincode}"

DEFAULT_HTTP_TIMEOUT = 6.0
HTTP_HEADERS: Dict[str, str] = {
    "Accept": "application/json",
    "User-Agent": "MIRA-Engine/1.0 (https://github.com/DhirajKarangale/Mira)",
}

SELF_LOCATION_TOKENS = {
    "me",
    "my location",
    "my current location",
    "my place",
    "my city",
    "my home",
    "my address",
    "here",
    "where i am",
    "where i live",
    "current location",
}
