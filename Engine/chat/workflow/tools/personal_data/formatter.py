from __future__ import annotations

from typing import Any, Dict

from vault_logger import log_error

from .client import FIELD_LABELS


def format_personal_data_response(query: str, result: Dict[str, Any]) -> str:
    """
    Formats verified personal data into a concise, accurate response without fabricating unset values.
    """
    data = result.get("data") or {}
    requested = result.get("requested_fields") or []
    missing = result.get("missing_fields") or []

    if not data:
        if len(requested) == 1:
            label = FIELD_LABELS.get(requested[0], requested[0].replace("_", " "))
            return (
                f"Your {label.lower()} is not configured in your User Profile yet. "
                "You can add it in the User settings page."
            )
        return (
            "Your requested personal details are not configured in your User Profile yet. "
            "You can add them in the User settings page."
        )

    # For single-field lookups, return a crisp deterministic answer directly
    if len(requested) == 1 and requested[0] in data:
        key = requested[0]
        label = FIELD_LABELS.get(key, key.replace("_", " ").title())
        return f"Your {label.lower()} is **{data[key]}**."

    # Build verified facts block
    facts_lines = []
    for key in requested:
        if key in data:
            label = FIELD_LABELS.get(key, key.replace("_", " ").title())
            facts_lines.append(f"- **{label}**: {data[key]}")
    if not facts_lines:
        for key, val in data.items():
            label = FIELD_LABELS.get(key, key.replace("_", " ").title())
            facts_lines.append(f"- **{label}**: {val}")

    missing_labels = [FIELD_LABELS.get(m, m.replace("_", " ")) for m in missing if m not in ("role", "notes")]
    facts_text = "\n".join(facts_lines)

    # Coordinate-pair lookup (latitude + longitude)
    if set(requested) == {"latitude", "longitude"} and "latitude" in data and "longitude" in data:
        return f"Your saved coordinates are **Latitude {data['latitude']}**, **Longitude {data['longitude']}**."

    # Use LLM for natural phrasing when answering compound/conversational questions, with deterministic fallback
    prompt = f"""You are MIRA.

User Query: "{query}"

Verified User Profile Data (from Vault):
{facts_text}
{"Unset Requested Fields: " + ", ".join(missing_labels) if missing_labels else ""}

Instructions:
1. Answer strictly what the user asked using ONLY the verified user profile data above.
2. Preserve exact spelling, emails, phone numbers, addresses, postal codes, and coordinates verbatim.
3. If a requested field is listed under Unset Requested Fields, clearly state it is not configured yet—never invent or guess it.
4. Keep the response concise and strictly in English.

Response:"""

    try:
        from llm import call_llm

        ans = call_llm(prompt, work="general").strip()
        if ans and "The AI request could not be completed" not in ans and "NO_LLM_KEYS" not in ans:
            return ans
    except Exception as e:
        log_error(f"[PersonalDataTool] LLM response formatting failed: {e}")

    return "Here are your saved details:\n" + facts_text
