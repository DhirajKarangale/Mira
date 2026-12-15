from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional


def clean_admin_name(val: Optional[str]) -> str:
    """Cleans administrative suffixes like District, Subdistrict, County, Taluk, etc."""
    if not val:
        return ""
    cleaned = re.sub(
        r"\b(subdistrict|sub-district|district|county|taluk|taluka|tehsil|ward|zone\s*\d*)\b",
        "",
        str(val),
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s*\([A-Z0-9\s-]+\)", "", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip()


def is_postal_code_string(val: Optional[str]) -> bool:
    """Tests whether a string looks like a postal / PIN / ZIP code."""
    if not val:
        return False
    clean = str(val).strip()
    if not re.search(r"\d", clean):
        return False
    return bool(
        re.match(r"^\d{3,10}$", clean)
        or re.match(r"^\d{5}-\d{4}$", clean)
        or re.match(r"^[A-Z0-9]{2,5}\s?[A-Z0-9]{2,4}$", clean, re.IGNORECASE)
    )


def resolve_city_from_geocoding(item: Dict[str, Any]) -> str:
    """Resolves primary city from a geocoding result dictionary."""
    raw_city = item.get("city")
    if raw_city and not is_postal_code_string(raw_city) and not re.match(r"^\d+", str(raw_city).strip()):
        return clean_admin_name(str(raw_city))

    clean_admin2 = clean_admin_name(item.get("admin2"))
    clean_admin3 = clean_admin_name(item.get("admin3"))
    name_clean = re.sub(r"^\d+[\s,-]*", "", str(item.get("name") or "")).strip()

    if not clean_admin2 or (name_clean and name_clean.lower() == clean_admin2.lower()):
        return "" if is_postal_code_string(name_clean) else name_clean
    if clean_admin3 and name_clean and name_clean.lower() == clean_admin3.lower():
        return name_clean
    if clean_admin2 and not is_postal_code_string(clean_admin2) and not re.match(r"^\d+", clean_admin2):
        return clean_admin2
    return name_clean if (name_clean and not is_postal_code_string(name_clean)) else ""


def get_spelling_variants(raw: str) -> List[str]:
    """Generates common transliteration variants for location queries."""
    variants = [raw]
    lower = raw.lower()
    if "ewadi" in lower:
        variants.append(re.sub(r"ewadi", "awadi", raw, flags=re.IGNORECASE))
    elif "awadi" in lower:
        variants.append(re.sub(r"awadi", "ewadi", raw, flags=re.IGNORECASE))

    if "pimpri" in lower:
        variants.append(re.sub(r"pimpri", "pimpari", raw, flags=re.IGNORECASE))
    elif "pimpari" in lower:
        variants.append(re.sub(r"pimpari", "pimpri", raw, flags=re.IGNORECASE))

    if "buldana" in lower:
        variants.append(re.sub(r"buldana", "buldhana", raw, flags=re.IGNORECASE))
    elif "buldhana" in lower:
        variants.append(re.sub(r"buldhana", "buldana", raw, flags=re.IGNORECASE))

    deduped: List[str] = []
    for v in variants:
        if v not in deduped:
            deduped.append(v)
    return deduped


def format_geocoding_address(item: Dict[str, Any]) -> str:
    """Formats a geocoding item into a clean, deduplicated human-readable address."""
    raw_name = str(item.get("name") or "").strip()
    is_postcode = is_postal_code_string(raw_name)
    primary_name = str(item.get("city") or item.get("admin2") or "") if is_postcode else raw_name

    candidates = [primary_name]
    for field in ("admin2", "admin1", "country"):
        val = str(item.get(field) or "").strip()
        if val and val.lower() not in primary_name.lower():
            candidates.append(val)

    seen = set()
    parts: List[str] = []
    for part in candidates:
        clean_p = part.strip()
        if clean_p and clean_p.lower() not in seen:
            seen.add(clean_p.lower())
            parts.append(clean_p)
    return ", ".join(parts)


def format_coordinates(lat: Optional[float], lon: Optional[float]) -> str:
    """Formats latitude/longitude with cardinal directions."""
    if lat is None or lon is None:
        return "Unknown"
    lat_dir = "N" if lat >= 0 else "S"
    lon_dir = "E" if lon >= 0 else "W"
    return f"{abs(lat):.4f}° {lat_dir}, {abs(lon):.4f}° {lon_dir}"


def deduplicate_geocoding_results(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deduplicates geocoding results within ~3.5 km when postal codes match."""
    unique: List[Dict[str, Any]] = []
    for item in items:
        formatted = format_geocoding_address(item).lower().strip()
        if not formatted:
            continue
        postcodes = item.get("postcodes") or []
        postal = str(postcodes[0]).strip().lower() if postcodes else ""
        name_lower = str(item.get("name") or "").lower().strip()
        admin2_lower = clean_admin_name(item.get("admin2")).lower()
        country_lower = str(item.get("country") or "").lower().strip()

        matched_existing: Optional[Dict[str, Any]] = None
        for existing in unique:
            ex_postcodes = existing.get("postcodes") or []
            ex_postal = str(ex_postcodes[0]).strip().lower() if ex_postcodes else ""
            if postal and ex_postal and postal != ex_postal:
                continue

            dist = math.hypot(
                float(existing.get("latitude", 0.0)) - float(item.get("latitude", 0.0)),
                float(existing.get("longitude", 0.0)) - float(item.get("longitude", 0.0)),
            )
            ex_formatted = format_geocoding_address(existing).lower().strip()
            ex_name = str(existing.get("name") or "").lower().strip()
            ex_admin2 = clean_admin_name(existing.get("admin2")).lower()
            ex_country = str(existing.get("country") or "").lower().strip()

            if ex_formatted == formatted and (postal == ex_postal or dist < 0.035):
                matched_existing = existing
                break
            if (ex_name == name_lower or ex_formatted == formatted) and ex_admin2 == admin2_lower and ex_country == country_lower and dist < 0.035:
                matched_existing = existing
                break

        if matched_existing is not None:
            if not matched_existing.get("postcodes") and postcodes:
                matched_existing["postcodes"] = list(postcodes)
            if not matched_existing.get("timezone") and item.get("timezone"):
                matched_existing["timezone"] = item.get("timezone")
        else:
            unique.append(dict(item))
    return unique


def haversine_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Computes great-circle distance in kilometers between two lat/lon pairs."""
    r = 6371.0088
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def compass_bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    """Computes cardinal compass direction from (lat1, lon1) to (lat2, lon2)."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dlambda = math.radians(lon2 - lon1)
    y = math.sin(dlambda) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlambda)
    deg = (math.degrees(math.atan2(y, x)) + 360.0) % 360.0
    dirs = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    return dirs[int((deg + 22.5) // 45.0) % 8]


def _extract_coords_pair(query: str) -> Optional[tuple[float, float]]:
    """Extracts latitude, longitude pair from text like '18.5204, 73.8567' or 'lat 18.52 lon 73.85'."""
    labeled = re.search(
        r"lat(?:itude)?\s*[:=]?\s*(-?\d{1,2}(?:\.\d+)?)\s*[,;\s]+(?:lon(?:gitude)?|lng)\s*[:=]?\s*(-?\d{1,3}(?:\.\d+)?)",
        query,
        re.IGNORECASE,
    )
    if labeled:
        lat, lon = float(labeled.group(1)), float(labeled.group(2))
        if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
            return lat, lon

    pair = re.search(r"(-?\d{1,2}\.\d{2,})\s*[,;\s]+\s*(-?\d{1,3}\.\d{2,})", query)
    if pair:
        lat, lon = float(pair.group(1)), float(pair.group(2))
        if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
            return lat, lon
    return None


def parse_location_action_from_query(query: str) -> Dict[str, Any]:
    """
    Infers the structured Location API action and arguments from a natural language query.
    Supports: reverse_geocode, distance, postal_lookup, timezone, user_location, search.
    """
    q = (query or "").strip()
    q_lower = q.lower()
    clean_q = re.sub(r"[\?\!\.]+$", "", q).strip()

    # 1. Reverse geocoding when coordinates are explicitly supplied
    coords = _extract_coords_pair(q)
    if coords is not None:
        return {
            "action": "reverse_geocode",
            "latitude": coords[0],
            "longitude": coords[1],
            "query": q,
        }

    # 2. Distance between two places (or user's location and a destination)
    dist_patterns = [
        r"(?:distance|how\s+far)\s+(?:is\s+it\s+)?(?:between|from)\s+(.+?)\s+(?:and|to)\s+(.+)$",
        r"how\s+far\s+(?:is|are)\s+(.+?)\s+from\s+(.+)$",
    ]
    for idx, pat in enumerate(dist_patterns):
        m = re.search(pat, clean_q, re.IGNORECASE)
        if m:
            part1 = m.group(1).strip(" ,.")
            part2 = m.group(2).strip(" ,.")
            if idx == 1:
                origin, destination = part2, part1
            else:
                origin, destination = part1, part2
            return {
                "action": "distance",
                "origin": origin,
                "destination": destination,
                "query": q,
            }

    # 3. Postal / PIN / ZIP code lookup
    pin_match = re.search(r"\b(\d{4,10})\b", clean_q)
    if any(k in q_lower for k in ("postal code", "postcode", "pin code", "pincode", "zip code", "zipcode")):
        if pin_match:
            return {"action": "postal_lookup", "query": pin_match.group(1)}
        target_m = re.search(
            r"(?:postal\s*code|postcode|pin\s*code|pincode|zip\s*code|zipcode)\s+(?:of|for|in)\s+(.+)$",
            clean_q,
            re.IGNORECASE,
        )
        if target_m:
            target = target_m.group(1).strip(" ,.")
            if target.lower() in ("my location", "my area", "my city", "here", "me", "my address"):
                return {"action": "user_location", "query": q}
            return {"action": "postal_lookup", "query": target}

    # 4. Timezone lookup for a specific city/place
    tz_m = re.search(r"(?:time\s*zone|timezone)\s+(?:of|for|in)\s+(.+)$", clean_q, re.IGNORECASE)
    if tz_m:
        target = tz_m.group(1).strip(" ,.")
        return {"action": "timezone", "query": target}

    # 5. Reverse / enrich user's saved location
    if any(k in q_lower for k in ("my current location", "reverse geocode my", "enrich my location")):
        return {"action": "user_location", "query": q}

    # 6. Generic place / coordinates / geocoding search
    loc_m = re.search(
        r"(?:coordinates?|lat(?:itude)?(?:\s*(?:and|&|/)\s*lon(?:gitude)?)?|location|where\s+is|geocode|lookup|find\s+place|elevation|population)\s+(?:of|for|is|in|at)?\s*(.+)$",
        clean_q,
        re.IGNORECASE,
    )
    target_query = loc_m.group(1).strip(" ,.") if loc_m else clean_q
    target_query = re.sub(r"^(?:the\s+)?(?:place|city|town|village|area|location)\s+(?:of|called|named)\s+", "", target_query, flags=re.IGNORECASE).strip()
    target_query = re.sub(r"\s+(?:located|situated)\s*$", "", target_query, flags=re.IGNORECASE).strip()

    return {"action": "search", "query": target_query or clean_q}


def is_location_api_query(query: str) -> bool:
    """
    Detects queries requiring live Location APIs (geocoding, reverse geocoding,
    PIN/postal lookup, coordinates, distance between places, city timezone/elevation).
    Strictly excludes weather, news, screen activity, and pure personal-data queries.
    """
    q = (query or "").strip().lower()
    if not q:
        return False

    # Exclusions
    if re.search(r"\b(weather|forecast|temperature|rain|raining|snow|humidity|wind\s+speed)\b", q):
        return False
    if re.search(r"\b(news|headlines|breaking|top\s+stories|articles?)\b", q):
        return False
    if re.search(r"\b(what\s+did\s+i|what\s+was\s+i|my\s+screen|my\s+activity|my\s+activities|my\s+work|did\s+i\s+open|did\s+i\s+use)\b", q):
        return False
    if re.search(r"\b(api\s+keys?|daily\s+suggestions?|redis|vault\s+database|worker\s+config|app\s+permissions?)\b", q):
        return False

    # Explicit coordinates pair -> reverse geocode
    if _extract_coords_pair(q) is not None:
        return True

    # Explicit distance query
    if re.search(r"\b(distance\s+(?:between|from)|how\s+far\s+(?:is|are))\b", q):
        return True

    # Postal / PIN code lookup (when NOT purely asking "what is my postal code")
    if re.search(r"\b(postal\s*code|postcode|pin\s*code|pincode|zip\s*code|zipcode)\b", q):
        if not re.search(r"\bmy\s+(?:postal\s*code|postcode|pin\s*code|pincode|zip\s*code|zipcode)\b", q):
            return True

    # Coordinates / geocoding / reverse geocoding of a place (when NOT "my coordinates")
    if re.search(r"\b(reverse\s+geocod|geocode|lat(?:itude)?\s*(?:and|&|/)\s*lon(?:gitude)?|coordinates?\s+(?:of|for))\b", q):
        if not re.search(r"\bmy\s+coordinates?\b", q):
            return True

    # "Where is <place> located" or "which district/state/country is <place> in"
    if re.search(r"\bwhere\s+is\s+(?!my\b)[a-zA-Z0-9\s,.-]{2,}\s*(?:located|situated)?\b", q):
        # Avoid matching things like "where is my phone" or "where is the file"
        if not re.search(r"\b(my\s+|the\s+file|the\s+code|that\s+implemented|in\s+mira|in\s+engine|in\s+vault)\b", q):
            return True

    if re.search(r"\b(?:time\s*zone|timezone|elevation|population)\s+(?:of|for)\s+(?!my\b)[a-zA-Z0-9\s,.-]{2,}\b", q):
        return True

    return False
