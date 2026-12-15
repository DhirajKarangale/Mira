from __future__ import annotations

import logging
import re
from typing import Any, Dict, Optional

from . import common as _common  # ensures sys.path initialized

logger = logging.getLogger("mira.engine.chat.mira_assistant.operations")


def handle_config_op(query: str, user_profile: Optional[Dict[str, Any]] = None) -> str:
    """
    Reads and updates MIRA configurations:
      - User profile (Name, location, role, notes, timezone)
      - Engine workers (chat_workers, poll intervals)
      - App permissions (Operator screen capture allow / deny list)
    """
    q = query.strip()
    q_lower = q.lower()

    import config_storage
    config_storage.init_config_storage()
    from config import CONFIG

    # 1. User Profile Update: e.g. "update my city to London" or "set my name to Alice"
    user_field_patterns = [
        (r'\b(?:update|set|change)\s+(?:my|user)\s+name\s*(?:to|=)?\s*([a-zA-Z\s\'-]+)\b', "user_name"),
        (r'\b(?:update|set|change)\s+(?:my|user)\s+email\s*(?:address)?\s*(?:to|=)?\s*([^\s,]+@[^\s,]+)\b', "email"),
        (r'\b(?:update|set|change)\s+(?:my|user)\s+(?:phone|mobile)(?:\s+number)?\s*(?:to|=)?\s*([\+\d\s().-]{7,20})\b', "phone_number"),
        (r'\b(?:update|set|change)\s+(?:my|user)\s+address\s*(?:to|=)?\s*(.+)\b', "address"),
        (r'\b(?:update|set|change)\s+(?:my|user)\s+(?:postal\s*code|postcode|pin\s*code|pincode|zip\s*code)\s*(?:to|=)?\s*([a-zA-Z0-9\s-]{2,20})\b', "postal_code"),
        (r'\b(?:update|set|change)\s+(?:my|user)\s+city\s*(?:to|=)?\s*([a-zA-Z\s]+)\b', "city"),
        (r'\b(?:update|set|change)\s+(?:my|user)\s+state\s*(?:to|=)?\s*([a-zA-Z\s]+)\b', "state"),
        (r'\b(?:update|set|change)\s+(?:my|user)\s+country\s*(?:to|=)?\s*([a-zA-Z\s]+)\b', "country"),
        (r'\b(?:update|set|change)\s+(?:my|user)\s+role\s*(?:to|=)?\s*(.+)\b', "role"),
        (r'\b(?:update|set|change)\s+(?:my|user)\s+notes\s*(?:to|=)?\s*(.+)\b', "notes"),
    ]

    for pat, field in user_field_patterns:
        m = re.search(pat, q, re.IGNORECASE)
        if m:
            val = m.group(1).strip()
            config_storage.update_configuration("user_details", {field: val})
            try:
                import requests
                from config import VAULT_URL, get_service_url
                v_url = VAULT_URL or get_service_url("vault")
                if v_url:
                    requests.post(f"{v_url.rstrip('/')}/user", json={field: val}, timeout=1.0)
            except Exception:
                pass
            CONFIG.get_user_profile(force_refresh=True)
            return f"✅ **User Profile Updated**: `{field}` set to **{val}**."

    # 2. Engine Worker Update: e.g. "update chat workers to 2" or "set chat poll time to 2.0"
    worker_patterns = [
        (r'\b(?:update|set)\s+chat\s*workers\s*(?:to|=)?\s*(\d+)\b', "chat_workers", int),
        (r'\b(?:update|set)\s+chat\s*(?:workers\s*)?poll\s*(?:time|interval)?\s*(?:to|=)?\s*(\d+(?:\.\d+)?)\b', "chat_workers_poll_time", float),
        (r'\b(?:update|set)\s+extraction\s*workers\s*(?:to|=)?\s*(\d+)\b', "screenshot_extraction_workers", int),
        (r'\b(?:update|set)\s+summarization\s*workers\s*(?:to|=)?\s*(\d+)\b', "screenshot_summarization_workers", int),
    ]

    for pat, key, type_fn in worker_patterns:
        m = re.search(pat, q_lower)
        if m:
            val = type_fn(m.group(1))
            config_storage.update_engine_workers({key: val})
            CONFIG.workers[key] = val
            return f"✅ **Engine Worker Configuration Updated**: `{key}` set to **{val}**."

    # 3. App Permissions: e.g. "allow app VS Code" or "blacklist Chrome"
    app_perm_match = re.search(r'\b(allow|permit|whitelist|block|blacklist|deny)\s+(?:app\s+)?([a-zA-Z0-9_\-\.\s]+)\b', q_lower)
    if app_perm_match:
        action_word = app_perm_match.group(1)
        app_name = app_perm_match.group(2).strip()
        is_allowed = action_word in ("allow", "permit", "whitelist")
        # Find matching app id in permissions
        apps = config_storage.get_all_app_permissions()
        matched_id = None
        for a in apps:
            if app_name in a.get("app_name", "").lower():
                matched_id = a.get("app_id")
                app_name = a.get("app_name")
                break
        if not matched_id:
            matched_id = app_name.lower().replace(" ", "_")

        config_storage.update_app_permission(matched_id, is_allowed)
        action_label = "Allowed (Capture Enabled)" if is_allowed else "Blacklisted (Capture Blocked)"
        return f"🛡️ **App Screen Capture Permission Updated**:\n- Application: **{app_name}**\n- Status: **{action_label}**"

    # 4. View Worker Config
    if any(w in q_lower for w in ("worker config", "show workers", "engine workers", "workers status")):
        workers = config_storage.get_engine_workers()
        lines = [
            "### ⚙️ Engine Worker Configuration",
            "",
            f"- **Chat Workers**: `{workers.get('chat_workers', 1)}` (Poll interval: `{workers.get('chat_workers_poll_time', 1.0)}s`)",
            f"- **OCR Extraction Workers**: `{workers.get('screenshot_extraction_workers', 1)}` (Poll: `{workers.get('screenshot_extraction_poll_time', 5.0)}s`)",
            f"- **Summarization Workers**: `{workers.get('screenshot_summarization_workers', 1)}` (Poll: `{workers.get('screenshot_summarization_poll_time', 5.0)}s`)",
            f"- **Embedding Store Workers**: `{workers.get('embedding_vector_store_workers', 1)}` (Poll: `{workers.get('embedding_vector_store_workers_poll_time', 1.0)}s`)",
        ]
        return "\n".join(lines)

    # 5. View App Permissions
    if any(w in q_lower for w in ("app permissions", "app capture permissions", "app blacklist", "capture permissions")):
        apps = config_storage.get_all_app_permissions()
        if not apps:
            return "No application permissions have been recorded yet."
        lines = [
            "### 🛡️ Operator Application Privacy & Capture Permissions",
            "",
            "| Application | Allowed to Capture | Last Discovered |",
            "| :--- | :---: | :--- |",
        ]
        for a in apps[:15]:
            allowed = "🟢 Yes" if a.get("allowed_to_capture") else "🔴 Blacklisted"
            lines.append(f"| **{a.get('app_name', 'Unknown')}** | {allowed} | {a.get('last_discovered', 'N/A')} |")
        return "\n".join(lines)

    # 6. Specific user profile field queries vs full profile
    prof = user_profile or {}
    if not prof:
        try:
            from chat.workflow.tools.personal_data.client import fetch_fresh_user_profile
            prof = fetch_fresh_user_profile(force_refresh=True)
        except Exception:
            prof = {}
    if not prof:
        prof = config_storage.get_configuration("user_details") or {}

    if re.search(r'\b(what\s+is|tell\s+me)\s+(?:my|user)\s+name\b', q_lower) or q_lower in ("my name", "what is my name", "user name"):
        return f"Your name is **{prof.get('user_name') or 'User'}**."
    elif any(w in q_lower for w in ("my email", "user email")):
        return f"Your email is **{prof.get('email') or 'Not set'}**."
    elif any(w in q_lower for w in ("my phone", "user phone", "my mobile")):
        return f"Your phone number is **{prof.get('phone_number') or 'Not set'}**."
    elif any(w in q_lower for w in ("postal code", "pin code", "pincode", "zip code")):
        return f"Your postal code is **{prof.get('postal_code') or 'Not set'}**."
    elif any(w in q_lower for w in ("my city", "my location", "where do i live", "my country", "my state", "where am i", "user city", "user location")):
        loc_str = ", ".join(str(prof.get(k)).strip() for k in ("city", "state", "country") if prof.get(k)) or "Not set"
        return f"Your location is set to **{loc_str}**."
    elif "my role" in q_lower or "user role" in q_lower:
        return f"Your role is set to **{prof.get('role') or 'Not set'}**."
    elif any(w in q_lower for w in ("my notes", "user notes", "my instructions")):
        return f"Your notes are: **{prof.get('notes') or 'None'}**."

    # Default: View User Profile
    loc_str = ", ".join(str(prof.get(k)).strip() for k in ("city", "state", "country") if prof.get(k)) or "Not set"
    coords_str = (
        f"{prof.get('latitude')}, {prof.get('longitude')}"
        if prof.get("latitude") is not None and prof.get("longitude") is not None
        else "Not set"
    )
    lines = [
        "### 👤 MIRA User Profile & Identity",
        "",
        f"- **Name**: **{prof.get('user_name') or 'User'}**",
        f"- **Email**: {prof.get('email') or 'Not set'}",
        f"- **Phone Number**: {prof.get('phone_number') or 'Not set'}",
        f"- **Address**: {prof.get('address') or 'Not set'}",
        f"- **Location**: {loc_str}",
        f"- **Postal / PIN Code**: {prof.get('postal_code') or 'Not set'}",
        f"- **Coordinates**: {coords_str}",
        f"- **Role**: {prof.get('role') or 'Not set'}",
        f"- **Timezone**: {prof.get('timezone') or 'Asia/Kolkata'}",
        f"- **Notes & Instructions**: {prof.get('notes') or 'None'}",
    ]
    return "\n".join(lines)

