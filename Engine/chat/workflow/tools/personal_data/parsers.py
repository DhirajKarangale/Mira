from __future__ import annotations

import re
from typing import List


def infer_requested_personal_fields(query: str) -> List[str]:
    """
    Infers which user_details fields are relevant to a natural-language personal query.
    Returns canonical field names (or ['all'] when broad profile details are requested).
    """
    q = (query or "").strip().lower()
    if not q:
        return ["all"]

    fields: List[str] = []

    if re.search(r"\b(my\s+(?:full\s+)?name|who\s+am\s+i|what\s+is\s+my\s+(?:full\s+)?name|call\s+me)\b", q):
        fields.append("user_name")
    if re.search(r"\b(email|e-mail|mail\s+id|email\s+address)\b", q):
        fields.append("email")
    if re.search(r"\b(phone|mobile|cell|telephone|contact\s+number|phone\s+number)\b", q):
        fields.append("phone_number")
    if re.search(r"\b(contact\s+details|contact\s+info|contact\s+information)\b", q):
        fields.extend(["user_name", "email", "phone_number"])
    if re.search(r"\b(postal\s*code|postcode|pin\s*code|pincode|zip\s*code|zipcode)\b", q):
        fields.append("postal_code")
    if re.search(r"\b(coordinates?|lat\s*long|lat/lon|latitude|longitude)\b", q):
        fields.extend(["latitude", "longitude"])
    if re.search(r"\b(address|where\s+do\s+i\s+live|my\s+residence|my\s+home)\b", q):
        fields.extend(["address", "city", "state", "country", "postal_code"])
    if re.search(r"\b(my\s+location|where\s+am\s+i|where\s+i\s+live)\b", q):
        fields.extend(["address", "city", "state", "country", "postal_code", "latitude", "longitude"])
    if re.search(r"\b(city|town)\b", q):
        fields.append("city")
    if re.search(r"\b(state|province)\b", q):
        fields.append("state")
    if re.search(r"\b(country|nation)\b", q):
        fields.append("country")
    if re.search(r"\b(time\s*zone|timezone|my\s+tz)\b", q):
        fields.append("timezone")
    if re.search(r"\b(my\s+role|my\s+job|my\s+title|my\s+occupation|role)\b", q):
        fields.append("role")
    if re.search(r"\b(my\s+notes|my\s+instructions|my\s+bio)\b", q):
        fields.append("notes")

    if not fields or re.search(
        r"\b(personal\s+(?:data|info|information|details)|about\s+me|all\s+my\s+details|my\s+details|my\s+profile)\b",
        q,
    ):
        if not fields:
            return ["all"]

    deduped: List[str] = []
    for f in fields:
        if f not in deduped:
            deduped.append(f)
    return deduped


def is_personal_data_query(query: str) -> bool:
    """
    Detects direct user personal data lookups (name, email, phone, address, postal code,
    coordinates, location, timezone, role, notes, personal details).
    Excludes screen activity queries, weather/news queries, MIRA config mutations,
    and creative writing tasks better served by general LLM with tool access.
    """
    q = (query or "").strip().lower()
    if not q:
        return False

    # Exclude screen activity / weather / news / MIRA operational commands
    excluded_patterns = (
        r"\b(weather|forecast|temperature|rain|raining|snow|humidity)\b",
        r"\b(news|headlines|breaking|top\s+stories)\b",
        r"\b(what\s+did\s+i|what\s+was\s+i|my\s+screen|my\s+activity|my\s+activities|my\s+work|screen\s+time|did\s+i\s+open|did\s+i\s+use)\b",
        r"\b(api\s+keys?|daily\s+suggestions?|redis|vault\s+database|worker\s+config|app\s+permissions?)\b",
        r"\b(update|set|change|edit|modify)\s+my\b",
        r"\b(distance|how\s+far|km\s+from|miles\s+from|away\s+from)\b",
        r"\b(write|draft|compose|create|generate|format|make)\b",
    )
    for pat in excluded_patterns:
        if re.search(pat, q):
            return False

    # Keep "show user profile" / "user profile configuration" compatible with mira_assistant
    if re.search(r"\b(user\s+profile|user\s+details|who\s+am\s+i\s+in\s+mira)\b", q):
        return False

    direct_patterns = (
        r"\b(what\s+is|what's|whats|tell\s+me|show\s+me|give\s+me|check|get|find|do\s+you\s+know|what\s+are)\s+(?:my\s+)?(full\s+)?(name|email|e-mail|email\s+address|phone\s*number|mobile\s*number|contact\s*number|contact\s+details|contact\s+info|address|full\s+address|postal\s*code|postcode|pin\s*code|pincode|zip\s*code|zipcode|coordinates?|latitude|longitude|location|city|state|country|time\s*zone|timezone|role|notes|personal\s+(?:data|info|information|details))\b",
        r"\b(my\s+(?:email|e-mail|phone\s*number|mobile\s*number|contact\s*number|address|postal\s*code|postcode|pin\s*code|pincode|zip\s*code|zipcode|coordinates?|latitude|longitude|personal\s+(?:data|info|information|details)))\b",
        r"^(?:who\s+am\s+i|where\s+do\s+i\s+live|where\s+am\s+i|what\s+is\s+my\s+name|what's\s+my\s+name|what\s+do\s+you\s+know\s+about\s+me)\s*[\?\.\!]*$",
        r"\b(where\s+do\s+i\s+live|what\s+do\s+you\s+know\s+about\s+me|which\s+city\s+do\s+i\s+live|which\s+timezone\s+am\s+i\s+in|what\s+timezone\s+am\s+i\s+in)\b",
    )
    return any(re.search(pat, q) for pat in direct_patterns)
