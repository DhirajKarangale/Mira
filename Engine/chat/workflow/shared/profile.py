from __future__ import annotations

from typing import Any, Dict


def format_user_location(user_profile: Dict[str, Any], default: str = "") -> str:
    """Formats city, state, country from a user profile dictionary."""
    location_parts = [
        user_profile.get("city"),
        user_profile.get("state"),
        user_profile.get("country"),
    ]
    joined = ", ".join(str(p).strip() for p in location_parts if p and str(p).strip())
    return joined if joined else default
