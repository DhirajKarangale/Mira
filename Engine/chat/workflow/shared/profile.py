from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple


PERSONAL_DATA_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("user_name", "Name"),
    ("email", "Email"),
    ("phone_number", "Phone Number"),
    ("address", "Address"),
    ("city", "City"),
    ("state", "State"),
    ("country", "Country"),
    ("postal_code", "Postal / PIN Code"),
    ("latitude", "Latitude"),
    ("longitude", "Longitude"),
    ("timezone", "Timezone"),
    ("role", "Role"),
    ("notes", "Notes"),
)


def format_user_location(user_profile: Dict[str, Any], default: str = "") -> str:
    """Formats city, state, country from a user profile dictionary."""
    location_parts = [
        user_profile.get("city"),
        user_profile.get("state"),
        user_profile.get("country"),
    ]
    joined = ", ".join(str(p).strip() for p in location_parts if p and str(p).strip())
    return joined if joined else default


def format_user_personal_context(
    user_profile: Optional[Dict[str, Any]],
    user_timezone: Optional[str] = None,
    fields: Optional[Iterable[str]] = None,
) -> str:
    """Formats non-empty user personal details into concise key-value lines."""
    profile = dict(user_profile or {})
    if user_timezone and not profile.get("timezone"):
        profile["timezone"] = str(user_timezone)

    allowed = {f.strip().lower() for f in fields} if fields else None
    lines: List[str] = []
    for key, label in PERSONAL_DATA_FIELDS:
        if allowed is not None and key not in allowed:
            continue
        val = profile.get(key)
        if val is not None and str(val).strip() != "":
            lines.append(f"- {label}: {str(val).strip()}")
    return "\n".join(lines)

