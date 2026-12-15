from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import requests

from vault_logger import log, log_error

from ..personal_data.client import fetch_fresh_user_profile
from .constants import (
    DEFAULT_HTTP_TIMEOUT,
    HTTP_HEADERS,
    INDIA_POST_PIN_URL,
    NOMINATIM_REVERSE_URL,
    NOMINATIM_SEARCH_URL,
    OPEN_METEO_GEOCODING_URL,
    PHOTON_REVERSE_URL,
    PHOTON_SEARCH_URL,
    SELF_LOCATION_TOKENS,
)
from .parsers import (
    clean_admin_name,
    compass_bearing,
    deduplicate_geocoding_results,
    format_coordinates,
    format_geocoding_address,
    get_spelling_variants,
    haversine_distance_km,
    resolve_city_from_geocoding,
)

logger = logging.getLogger("mira.engine.chat.workflow.location_tool")


def _photon_reverse_postcode(lat: float, lon: float) -> str:
    try:
        res = requests.get(
            PHOTON_REVERSE_URL,
            params={"lat": lat, "lon": lon},
            headers=HTTP_HEADERS,
            timeout=DEFAULT_HTTP_TIMEOUT,
        )
        if res.status_code == 200:
            features = res.json().get("features") or []
            if features:
                pc = (features[0].get("properties") or {}).get("postcode")
                if pc:
                    return str(pc).strip()
    except Exception:
        pass
    return ""


def _enrich_item(item: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(item)
    out["formatted_address"] = format_geocoding_address(out)
    postcodes = out.get("postcodes") or []
    out["postal_code"] = str(postcodes[0]).strip() if postcodes else out.get("postal_code", "")
    out["coordinates_formatted"] = format_coordinates(out.get("latitude"), out.get("longitude"))
    return out


def search_locations(location: str, count: int = 5) -> List[Dict[str, Any]]:
    """
    Multi-provider global location lookup matching MIRA's Client location service:
      1. India Post PIN Code API (6-digit Indian PIN codes) + Photon coordinates
      2. Open-Meteo Geocoding API (global cities, towns, timezone, elevation, population)
      3. Photon OSM Geocoding (high-accuracy localities, streets, postcodes)
      4. OpenStreetMap Nominatim Search fallback
    """
    query = (location or "").strip()
    if not query or len(query) < 2:
        return []

    is_numeric_postal = bool(re.match(r"^\d{3,10}$", query))
    is_indian_pin = bool(re.match(r"^\d{6}$", query))
    lower_query = query.lower()
    query_numbers = re.findall(r"\b\d+\b", query)
    query_variants = get_spelling_variants(query)

    collected: List[Dict[str, Any]] = []

    # 1. Special handling for 6-digit Indian PIN codes
    if is_indian_pin:
        try:
            ip_res = requests.get(
                INDIA_POST_PIN_URL.format(pincode=query),
                headers=HTTP_HEADERS,
                timeout=DEFAULT_HTTP_TIMEOUT,
            )
            if ip_res.status_code == 200:
                ip_data = ip_res.json()
                post_offices = (ip_data[0] or {}).get("PostOffice") if isinstance(ip_data, list) and ip_data else None
                if isinstance(post_offices, list) and post_offices:
                    first_po = post_offices[0]
                    district = first_po.get("District") or ""
                    state = first_po.get("State") or ""

                    pin_lat: Optional[float] = None
                    pin_lon: Optional[float] = None
                    try:
                        ph_res = requests.get(
                            PHOTON_SEARCH_URL,
                            params={"q": f"{query}, {district or 'India'}", "limit": 1},
                            headers=HTTP_HEADERS,
                            timeout=DEFAULT_HTTP_TIMEOUT,
                        )
                        if ph_res.status_code == 200:
                            feats = ph_res.json().get("features") or []
                            if feats and feats[0].get("geometry", {}).get("coordinates"):
                                coords = feats[0]["geometry"]["coordinates"]
                                pin_lon = float(coords[0])
                                pin_lat = float(coords[1])
                    except Exception:
                        pass

                    if (pin_lat is None or pin_lon is None) and district:
                        try:
                            om_res = requests.get(
                                OPEN_METEO_GEOCODING_URL,
                                params={"name": district, "count": 1, "language": "en", "format": "json"},
                                headers=HTTP_HEADERS,
                                timeout=DEFAULT_HTTP_TIMEOUT,
                            )
                            if om_res.status_code == 200:
                                om_results = om_res.json().get("results") or []
                                if om_results:
                                    pin_lat = float(om_results[0]["latitude"])
                                    pin_lon = float(om_results[0]["longitude"])
                        except Exception:
                            pass

                    if pin_lat is not None and pin_lon is not None:
                        collected.append(
                            {
                                "id": int(query) * 100,
                                "name": district or query,
                                "city": district,
                                "latitude": pin_lat,
                                "longitude": pin_lon,
                                "country": "India",
                                "country_code": "IN",
                                "admin1": state,
                                "admin2": district,
                                "postcodes": [query],
                                "source": "india_post",
                            }
                        )
                    for idx, po in enumerate(post_offices[: max(count, 5)]):
                        raw_po_name = re.sub(r"\s+", " ", str(po.get("Name") or "")).strip()
                        if not raw_po_name or raw_po_name.lower() == district.lower():
                            continue
                        if pin_lat is not None and pin_lon is not None:
                            collected.append(
                                {
                                    "id": int(query) * 100 + idx + 1,
                                    "name": f"{raw_po_name}, {district}" if district else raw_po_name,
                                    "city": district,
                                    "latitude": pin_lat,
                                    "longitude": pin_lon,
                                    "country": "India",
                                    "country_code": "IN",
                                    "admin1": state,
                                    "admin2": po.get("Block") or district,
                                    "postcodes": [query],
                                    "source": "india_post",
                                }
                            )
        except Exception as e:
            logger.debug(f"[LocationTool] India Post lookup notice for '{query}': {e}")

    # 2. Open-Meteo Geocoding API
    if not is_numeric_postal:
        om_candidates = list(query_variants)
        if "," in query:
            first_part = query.split(",")[0].strip()
            if first_part and first_part not in om_candidates:
                om_candidates.append(first_part)

        for variant in om_candidates:
            try:
                res = requests.get(
                    OPEN_METEO_GEOCODING_URL,
                    params={
                        "name": variant,
                        "count": max(count * 2, 10),
                        "language": "en",
                        "format": "json",
                    },
                    headers=HTTP_HEADERS,
                    timeout=DEFAULT_HTTP_TIMEOUT,
                )
                if res.status_code == 200:
                    results = res.json().get("results") or []
                    if results:
                        for r in results:
                            item = dict(r)
                            item["city"] = resolve_city_from_geocoding(item)
                            item["source"] = "open_meteo"
                            collected.append(item)
                        break
            except Exception as e:
                logger.debug(f"[LocationTool] Open-Meteo lookup notice for '{variant}': {e}")

    # 3. Photon OSM Geocoding (also enriches Open-Meteo entries with postal codes)
    photon_features: List[Dict[str, Any]] = []
    try:
        for variant in query_variants:
            ph_res = requests.get(
                PHOTON_SEARCH_URL,
                params={"q": variant, "limit": max(count * 2, 10)},
                headers=HTTP_HEADERS,
                timeout=DEFAULT_HTTP_TIMEOUT,
            )
            if ph_res.status_code == 200:
                feats = ph_res.json().get("features") or []
                photon_features.extend(feats)
                for idx, f in enumerate(feats):
                    p = f.get("properties") or {}
                    osm_key = p.get("osm_key")
                    if osm_key in ("amenity", "office", "shop", "building", "craft"):
                        continue
                    coords = (f.get("geometry") or {}).get("coordinates") or []
                    if len(coords) < 2:
                        continue
                    primary_name = p.get("name") or p.get("street") or p.get("city") or query
                    city = p.get("city") or p.get("district") or p.get("county") or ""
                    admin2 = clean_admin_name(p.get("district") or p.get("county") or city)
                    display_name = f"{primary_name}, {city}" if (city and primary_name.lower() != city.lower()) else primary_name

                    collected.append(
                        {
                            "id": 8000000 + int(p.get("osm_id") or idx),
                            "name": display_name,
                            "city": city or display_name,
                            "latitude": float(coords[1]),
                            "longitude": float(coords[0]),
                            "country": p.get("country") or "",
                            "country_code": str(p.get("countrycode")).upper() if p.get("countrycode") else None,
                            "admin1": p.get("state") or "",
                            "admin2": admin2,
                            "postcodes": [str(p["postcode"]).strip()] if p.get("postcode") else [],
                            "source": "photon",
                        }
                    )
                if feats:
                    break
    except Exception as e:
        logger.debug(f"[LocationTool] Photon lookup notice for '{query}': {e}")

    # 4. Nominatim Search fallback if Open-Meteo and Photon both returned nothing
    if not collected:
        try:
            nom_res = requests.get(
                NOMINATIM_SEARCH_URL,
                params={"q": query, "format": "json", "addressdetails": 1, "limit": max(count, 5)},
                headers=HTTP_HEADERS,
                timeout=DEFAULT_HTTP_TIMEOUT,
            )
            if nom_res.status_code == 200:
                nom_items = nom_res.json()
                if isinstance(nom_items, list):
                    for idx, n in enumerate(nom_items):
                        addr = n.get("address") or {}
                        city = (
                            addr.get("city")
                            or addr.get("town")
                            or addr.get("village")
                            or clean_admin_name(addr.get("state_district") or addr.get("county"))
                            or ""
                        )
                        name = n.get("name") or city or str(n.get("display_name", "")).split(",")[0].strip()
                        pc = addr.get("postcode")
                        collected.append(
                            {
                                "id": 9000000 + idx,
                                "name": name,
                                "city": city or name,
                                "latitude": float(n["lat"]),
                                "longitude": float(n["lon"]),
                                "country": addr.get("country") or "",
                                "country_code": str(addr.get("country_code")).upper() if addr.get("country_code") else None,
                                "admin1": addr.get("state") or "",
                                "admin2": clean_admin_name(addr.get("state_district") or addr.get("county")),
                                "postcodes": [str(pc).strip()] if pc else [],
                                "source": "nominatim",
                            }
                        )
        except Exception as e:
            logger.debug(f"[LocationTool] Nominatim search fallback notice for '{query}': {e}")

    # Enrich missing postcodes on Open-Meteo items using nearby Photon features
    if photon_features:
        for item in collected:
            if not item.get("postcodes"):
                for pf in photon_features:
                    pc = (pf.get("properties") or {}).get("postcode")
                    coords = (pf.get("geometry") or {}).get("coordinates") or []
                    if pc and len(coords) >= 2:
                        dist = ((float(coords[1]) - float(item["latitude"])) ** 2 + (float(coords[0]) - float(item["longitude"])) ** 2) ** 0.5
                        if dist < 0.08:
                            item["postcodes"] = [str(pc).strip()]
                            break

    # Strict standalone-number validation
    valid_results: List[Dict[str, Any]] = []
    for item in collected:
        full_text = " ".join(
            [
                str(item.get("name") or ""),
                str(item.get("city") or ""),
                str(item.get("admin2") or ""),
                str(item.get("admin1") or ""),
                str(item.get("country") or ""),
                " ".join(str(p) for p in (item.get("postcodes") or [])),
            ]
        ).lower()
        if all(re.search(rf"\b{re.escape(num)}\b", full_text, re.IGNORECASE) for num in query_numbers):
            valid_results.append(item)

    deduped = deduplicate_geocoding_results(valid_results)

    # Ranking: exact match -> starts with -> has timezone/population -> has postal code
    def _rank_key(it: Dict[str, Any]) -> tuple[int, int, int, int]:
        name_low = str(it.get("name") or "").lower()
        exact = 0 if (name_low == lower_query or name_low.startswith(f"{lower_query},")) else 1
        starts = 0 if name_low.startswith(lower_query) else 1
        has_tz = 0 if it.get("timezone") else 1
        has_pc = 0 if it.get("postcodes") else 1
        return (exact, starts, has_tz, has_pc)

    deduped.sort(key=_rank_key)
    top = [_enrich_item(it) for it in deduped[:count]]

    # Enrich top item's postal code via reverse geocoding if still missing
    if top and not top[0].get("postal_code"):
        pc = _photon_reverse_postcode(float(top[0]["latitude"]), float(top[0]["longitude"]))
        if pc:
            top[0]["postal_code"] = pc
            top[0]["postcodes"] = [pc]

    return top


def reverse_geocode(latitude: float, longitude: float) -> Optional[Dict[str, Any]]:
    """
    Converts (latitude, longitude) coordinates into human-readable address details
    using Photon Reverse Geocoding and OpenStreetMap Nominatim Reverse fallback.
    """
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (ValueError, TypeError):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None

    result: Dict[str, Any] = {
        "latitude": lat,
        "longitude": lon,
        "coordinates_formatted": format_coordinates(lat, lon),
    }

    # 1. Photon Reverse Geocoding
    try:
        ph_res = requests.get(
            PHOTON_REVERSE_URL,
            params={"lat": lat, "lon": lon},
            headers=HTTP_HEADERS,
            timeout=DEFAULT_HTTP_TIMEOUT,
        )
        if ph_res.status_code == 200:
            feats = ph_res.json().get("features") or []
            if feats:
                p = feats[0].get("properties") or {}
                result.update(
                    {
                        "name": p.get("name") or p.get("street") or p.get("city") or "",
                        "street": p.get("street") or "",
                        "locality": p.get("district") or p.get("suburb") or "",
                        "city": p.get("city") or clean_admin_name(p.get("county")) or "",
                        "state": p.get("state") or "",
                        "country": p.get("country") or "",
                        "country_code": str(p.get("countrycode")).upper() if p.get("countrycode") else "",
                        "postal_code": str(p.get("postcode")).strip() if p.get("postcode") else "",
                        "source": "photon_reverse",
                    }
                )
    except Exception as e:
        logger.debug(f"[LocationTool] Photon reverse notice: {e}")

    # 2. Nominatim Reverse Geocoding (enrich missing address or primary fallback)
    if not result.get("city") or not result.get("postal_code") or not result.get("country"):
        try:
            nom_res = requests.get(
                NOMINATIM_REVERSE_URL,
                params={"lat": lat, "lon": lon, "format": "json", "addressdetails": 1},
                headers=HTTP_HEADERS,
                timeout=DEFAULT_HTTP_TIMEOUT,
            )
            if nom_res.status_code == 200:
                data = nom_res.json()
                addr = data.get("address") or {}
                city = (
                    addr.get("city")
                    or addr.get("town")
                    or addr.get("municipality")
                    or clean_admin_name(addr.get("city_district") or addr.get("state_district") or addr.get("county"))
                    or addr.get("village")
                    or ""
                )
                result["name"] = result.get("name") or data.get("name") or addr.get("suburb") or city
                result["locality"] = result.get("locality") or addr.get("suburb") or addr.get("neighbourhood") or ""
                result["city"] = result.get("city") or city
                result["state"] = result.get("state") or addr.get("state") or ""
                result["country"] = result.get("country") or addr.get("country") or ""
                result["country_code"] = result.get("country_code") or (
                    str(addr.get("country_code")).upper() if addr.get("country_code") else ""
                )
                result["postal_code"] = result.get("postal_code") or str(addr.get("postcode") or "").strip()
                result["display_name"] = data.get("display_name") or ""
                result.setdefault("source", "nominatim_reverse")
        except Exception as e:
            logger.debug(f"[LocationTool] Nominatim reverse notice: {e}")

    if not any(result.get(k) for k in ("name", "city", "state", "country", "display_name")):
        return None

    if not result.get("formatted_address"):
        parts = []
        for k in ("name", "locality", "city", "state", "country"):
            val = str(result.get(k) or "").strip()
            if val and val.lower() not in [p.lower() for p in parts]:
                parts.append(val)
        result["formatted_address"] = result.get("display_name") or ", ".join(parts)

    return result


def _resolve_endpoint_coords(
    place: str,
    user_profile: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    clean = (place or "").strip()
    if not clean:
        return None

    low = clean.lower().strip(" .?!")
    if low in SELF_LOCATION_TOKENS or low.startswith("my "):
        prof = fetch_fresh_user_profile(user_profile=user_profile, force_refresh=not bool(user_profile))
        lat = prof.get("latitude")
        lon = prof.get("longitude")
        loc_parts = [prof.get("city"), prof.get("state"), prof.get("country")]
        loc_label = ", ".join(str(p).strip() for p in loc_parts if p and str(p).strip())
        if lat is not None and lon is not None:
            try:
                return {
                    "label": loc_label or "Your Saved Location",
                    "latitude": float(lat),
                    "longitude": float(lon),
                    "from_user_profile": True,
                }
            except (ValueError, TypeError):
                pass
        if loc_label:
            hits = search_locations(loc_label, count=1)
            if hits:
                return {
                    "label": hits[0].get("formatted_address") or loc_label,
                    "latitude": float(hits[0]["latitude"]),
                    "longitude": float(hits[0]["longitude"]),
                    "from_user_profile": True,
                }
        return None

    hits = search_locations(clean, count=1)
    if hits:
        return {
            "label": hits[0].get("formatted_address") or hits[0].get("name") or clean,
            "latitude": float(hits[0]["latitude"]),
            "longitude": float(hits[0]["longitude"]),
            "from_user_profile": False,
        }
    return None


def calculate_distance(
    origin: str,
    destination: str,
    user_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Calculates great-circle distance and bearing between two places (or user's saved location)."""
    orig = _resolve_endpoint_coords(origin, user_profile=user_profile)
    if not orig:
        return {
            "status": "origin_not_found",
            "message": f"Could not resolve origin location '{origin}'.",
        }
    dest = _resolve_endpoint_coords(destination, user_profile=user_profile)
    if not dest:
        return {
            "status": "destination_not_found",
            "message": f"Could not resolve destination location '{destination}'.",
        }

    km = haversine_distance_km(orig["latitude"], orig["longitude"], dest["latitude"], dest["longitude"])
    miles = km * 0.621371
    bearing = compass_bearing(orig["latitude"], orig["longitude"], dest["latitude"], dest["longitude"])

    return {
        "status": "success",
        "action": "distance",
        "origin": orig,
        "destination": dest,
        "distance_km": round(km, 2),
        "distance_miles": round(miles, 2),
        "bearing": bearing,
    }


def execute_location_tool(
    action: str = "search",
    query: Optional[str] = None,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    origin: Optional[str] = None,
    destination: Optional[str] = None,
    count: int = 5,
    user_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Unified Location API tool dispatcher:
      - search / postal_lookup / timezone: Multi-provider geocoding & PIN lookup
      - reverse_geocode: Coordinates -> full address & postal code
      - distance: Great-circle distance & bearing between places (supports 'my location')
      - user_location: Reads user's Vault coordinates/city and enriches via reverse/forward geocoding
    """
    act = (action or "search").strip().lower()
    log(f"[LocationTool] Executing action='{act}', query='{query}', lat={latitude}, lon={longitude}")

    try:
        if act == "reverse_geocode":
            if latitude is None or longitude is None:
                return {"status": "invalid_input", "action": act, "message": "Both latitude and longitude are required."}
            rev = reverse_geocode(latitude, longitude)
            if not rev:
                return {
                    "status": "not_found",
                    "action": act,
                    "message": f"No address found for coordinates ({latitude}, {longitude}).",
                }
            return {"status": "success", "action": act, "result": rev}

        if act == "distance":
            if not origin or not destination:
                return {"status": "invalid_input", "action": act, "message": "Both origin and destination are required."}
            return calculate_distance(origin, destination, user_profile=user_profile)

        if act == "user_location":
            prof = fetch_fresh_user_profile(user_profile=user_profile, force_refresh=not bool(user_profile))
            lat = prof.get("latitude")
            lon = prof.get("longitude")
            if lat is not None and lon is not None:
                rev = reverse_geocode(float(lat), float(lon))
                return {
                    "status": "success" if rev else "partial",
                    "action": act,
                    "profile_location": {
                        "address": prof.get("address"),
                        "city": prof.get("city"),
                        "state": prof.get("state"),
                        "country": prof.get("country"),
                        "postal_code": prof.get("postal_code") or (rev.get("postal_code") if rev else None),
                        "latitude": float(lat),
                        "longitude": float(lon),
                        "timezone": prof.get("timezone"),
                    },
                    "reverse_geocoded": rev,
                }
            loc_str = ", ".join(str(prof.get(k) or "").strip() for k in ("city", "state", "country") if prof.get(k))
            if loc_str:
                hits = search_locations(loc_str, count=1)
                return {
                    "status": "success" if hits else "not_found",
                    "action": act,
                    "query": loc_str,
                    "results": hits,
                }
            return {
                "status": "missing_location",
                "action": act,
                "message": "No location is configured in your User Profile yet.",
            }

        # Default: search / postal_lookup / timezone
        clean_q = (query or "").strip()
        if not clean_q:
            return {"status": "invalid_input", "action": act, "message": "A location query string is required."}
        hits = search_locations(clean_q, count=max(1, min(int(count or 5), 10)))
        if not hits:
            return {
                "status": "not_found",
                "action": act,
                "query": clean_q,
                "results": [],
                "message": f"No locations found matching '{clean_q}'.",
            }
        return {
            "status": "success",
            "action": act,
            "query": clean_q,
            "count": len(hits),
            "results": hits,
        }
    except Exception as e:
        log_error(f"[LocationTool] Execution error for action='{act}': {e}")
        return {"status": "error", "action": act, "message": f"Location API error: {e}"}
