from __future__ import annotations

import json
from typing import Any, Dict

from vault_logger import log_error


def _deterministic_location_answer(result: Dict[str, Any]) -> str:
    status = result.get("status")
    action = result.get("action")

    if status != "success":
        return str(result.get("message") or "Could not resolve the requested location.")

    if action == "distance":
        orig = result.get("origin") or {}
        dest = result.get("destination") or {}
        return (
            f"The straight-line distance from **{orig.get('label')}** to **{dest.get('label')}** "
            f"is **{result.get('distance_km')} km** ({result.get('distance_miles')} miles), heading **{result.get('bearing')}**."
        )

    if action == "reverse_geocode":
        rev = result.get("result") or {}
        addr = rev.get("formatted_address") or rev.get("city") or "Unknown location"
        pc = f" (Postal/PIN: {rev['postal_code']})" if rev.get("postal_code") else ""
        return f"Coordinates **{rev.get('coordinates_formatted')}** correspond to **{addr}**{pc}."

    if action == "user_location":
        pl = result.get("profile_location") or {}
        if pl:
            parts = [pl.get("city"), pl.get("state"), pl.get("country")]
            loc = ", ".join(str(p) for p in parts if p)
            pc = f", Postal/PIN: {pl['postal_code']}" if pl.get("postal_code") else ""
            return f"Your location is **{loc}**{pc} ({pl.get('latitude')}, {pl.get('longitude')})."

    results = result.get("results") or []
    if not results:
        return "No matching location results were found."

    top = results[0]
    addr = top.get("formatted_address") or top.get("name")
    coords = top.get("coordinates_formatted")
    pc = f", Postal/PIN: {top['postal_code']}" if top.get("postal_code") else ""
    tz = f", Timezone: {top['timezone']}" if top.get("timezone") else ""
    return f"**{addr}** — Coordinates: {coords} (`{top.get('latitude')}, {top.get('longitude')}`){pc}{tz}."


def synthesize_location_response(user_query: str, result: Dict[str, Any]) -> str:
    """
    Synthesizes a concise, factual English answer from verified Location API output.
    """
    if result.get("status") != "success":
        return _deterministic_location_answer(result)

    serialized = json.dumps(result, ensure_ascii=False, indent=2)
    if len(serialized) > 3500:
        serialized = serialized[:3500] + "\n..."

    prompt = f"""You are MIRA.

User Query: "{user_query}"

Verified Location API Result:
{serialized}

Instructions:
1. Answer strictly what the user asked using ONLY the verified Location API data above.
2. Preserve exact coordinates, postal/PIN codes, place names, distances, and timezones verbatim.
3. Never invent or extrapolate details not present in the API output.
4. Keep the answer concise, direct, and strictly in English.

Answer:"""

    try:
        from llm import call_llm

        ans = call_llm(prompt, work="general").strip()
        if ans and "The AI request could not be completed" not in ans and "NO_LLM_KEYS" not in ans:
            return ans
    except Exception as e:
        log_error(f"[LocationTool] LLM response synthesis failed: {e}")

    return _deterministic_location_answer(result)
