from __future__ import annotations

import logging
from pathlib import Path
import sys
from typing import Any, Dict, Iterable, List, Optional

from ...shared.profile import PERSONAL_DATA_FIELDS, format_user_personal_context
from ...timezone_helper import resolve_user_timezone

logger = logging.getLogger("mira.engine.chat.workflow.personal_data_tool")

CANONICAL_FIELDS: List[str] = [k for k, _ in PERSONAL_DATA_FIELDS]
FIELD_LABELS: Dict[str, str] = dict(PERSONAL_DATA_FIELDS)

FIELD_ALIASES: Dict[str, List[str]] = {
    "name": ["user_name"],
    "username": ["user_name"],
    "user_name": ["user_name"],
    "full_name": ["user_name"],
    "email": ["email"],
    "email_address": ["email"],
    "mail": ["email"],
    "phone": ["phone_number"],
    "phone_number": ["phone_number"],
    "mobile": ["phone_number"],
    "contact_number": ["phone_number"],
    "telephone": ["phone_number"],
    "contact": ["user_name", "email", "phone_number"],
    "contact_info": ["user_name", "email", "phone_number"],
    "address": ["address"],
    "full_address": ["address", "city", "state", "country", "postal_code"],
    "city": ["city"],
    "town": ["city"],
    "state": ["state"],
    "region": ["state"],
    "province": ["state"],
    "country": ["country"],
    "postal": ["postal_code"],
    "postal_code": ["postal_code"],
    "postcode": ["postal_code"],
    "pin": ["postal_code"],
    "pincode": ["postal_code"],
    "pin_code": ["postal_code"],
    "zip": ["postal_code"],
    "zipcode": ["postal_code"],
    "zip_code": ["postal_code"],
    "lat": ["latitude"],
    "latitude": ["latitude"],
    "lon": ["longitude"],
    "lng": ["longitude"],
    "long": ["longitude"],
    "longitude": ["longitude"],
    "coordinates": ["latitude", "longitude"],
    "coords": ["latitude", "longitude"],
    "location": ["address", "city", "state", "country", "postal_code", "latitude", "longitude"],
    "timezone": ["timezone"],
    "time_zone": ["timezone"],
    "tz": ["timezone"],
    "role": ["role"],
    "job": ["role"],
    "notes": ["notes"],
    "bio": ["notes"],
    "all": list(CANONICAL_FIELDS),
}


def normalize_requested_fields(fields: Optional[Iterable[str]]) -> List[str]:
    """Normalizes user or LLM-supplied field names into canonical Vault user_details keys."""
    if not fields:
        return list(CANONICAL_FIELDS)

    normalized: List[str] = []
    seen = set()
    for raw in fields:
        if raw is None:
            continue
        key = str(raw).strip().lower().replace(" ", "_").replace("-", "_")
        if not key:
            continue
        mapped = FIELD_ALIASES.get(key)
        if mapped is None and key in FIELD_LABELS:
            mapped = [key]
        if not mapped:
            continue
        for canonical in mapped:
            if canonical not in seen:
                seen.add(canonical)
                normalized.append(canonical)

    return normalized if normalized else list(CANONICAL_FIELDS)


def _has_meaningful_profile(profile: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(profile, dict) or not profile:
        return False
    for k, _ in PERSONAL_DATA_FIELDS:
        v = profile.get(k)
        if v is not None and str(v).strip() != "":
            return True
    return False


def fetch_fresh_user_profile(
    user_profile: Optional[Dict[str, Any]] = None,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    Retrieves the user's personal profile safely:
      1. If an explicit non-empty profile dict is supplied and force_refresh is False, uses it.
      2. Otherwise refreshes live from Vault via Engine config (Vault HTTP /user -> config_storage fallback).
      3. Resolves user timezone cleanly if not already present.
    """
    profile: Dict[str, Any] = {}
    if not force_refresh and _has_meaningful_profile(user_profile):
        profile = dict(user_profile or {})
    else:
        try:
            engine_dir = Path(__file__).resolve().parents[4]
            if str(engine_dir) not in sys.path:
                sys.path.insert(0, str(engine_dir))
            from config import get_user_profile

            fetched = get_user_profile(force_refresh=True)
            if isinstance(fetched, dict) and fetched:
                profile = dict(fetched)
        except Exception as e:
            logger.debug(f"[PersonalDataTool] Engine get_user_profile lookup notice: {e}")

        if not _has_meaningful_profile(profile):
            try:
                vault_dir = Path(__file__).resolve().parents[5] / "Vault"
                if str(vault_dir) not in sys.path:
                    sys.path.append(str(vault_dir))
                import config_storage

                if getattr(config_storage, "_DB_CONN", None) is None:
                    config_storage.init_config_storage()
                u_cfg = config_storage.get_configuration("user_details")
                if isinstance(u_cfg, dict) and u_cfg:
                    profile = dict(u_cfg)
            except Exception as e:
                logger.debug(f"[PersonalDataTool] Direct Vault fallback notice: {e}")

        if not _has_meaningful_profile(profile) and isinstance(user_profile, dict):
            profile = dict(user_profile)

    profile.pop("exists", None)
    profile.pop("message", None)

    tz = resolve_user_timezone(profile)
    if not profile.get("timezone"):
        profile["timezone"] = str(tz)

    return profile


def get_user_personal_data(
    fields: Optional[Iterable[str]] = None,
    user_profile: Optional[Dict[str, Any]] = None,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    Retrieves user personal data from Vault scoped strictly to requested fields (or all fields).
    Never invents missing fields; returns explicit `missing_fields` list when fields are unset.
    """
    profile = fetch_fresh_user_profile(user_profile=user_profile, force_refresh=force_refresh)
    target_fields = normalize_requested_fields(fields)

    data: Dict[str, Any] = {}
    missing_fields: List[str] = []
    available_fields: List[str] = []

    for key in CANONICAL_FIELDS:
        val = profile.get(key)
        if val is not None and str(val).strip() != "":
            available_fields.append(key)

    for key in target_fields:
        val = profile.get(key)
        if val is not None and str(val).strip() != "":
            data[key] = val.strip() if isinstance(val, str) else val
        else:
            missing_fields.append(key)

    formatted_summary = format_user_personal_context(
        profile,
        user_timezone=profile.get("timezone"),
        fields=target_fields,
    )

    return {
        "status": "success" if data else "empty",
        "requested_fields": target_fields,
        "data": data,
        "missing_fields": missing_fields,
        "available_fields": available_fields,
        "timezone": profile.get("timezone", "Asia/Kolkata"),
        "formatted_summary": formatted_summary,
    }
