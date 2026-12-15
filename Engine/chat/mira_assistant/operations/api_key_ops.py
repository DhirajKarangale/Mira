from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from .common import _mask_key

logger = logging.getLogger("mira.engine.chat.mira_assistant.operations")


def _check_key_presence_in_vault(candidate_key: str) -> Dict[str, Any]:
    """
    Directly queries all Vault configuration tables to verify whether a given API key exists.
    Checks GNews, Groq, Gemini, ElevenLabs, and OpenWeather configurations.
    """
    clean_cand = str(candidate_key).strip().lower().strip("'\"`")
    if not clean_cand:
        return {"found": False, "key": candidate_key, "provider": None, "counts": {}}

    import config_storage
    config_storage.init_config_storage()

    # 1. Check GNews
    gn = config_storage.get_gnews_config() or {}
    gkeys = gn.get("keys", [])
    for idx, k in enumerate(gkeys):
        k_clean = str(k).strip().lower()
        if clean_cand == k_clean or clean_cand in k_clean:
            return {
                "found": True,
                "provider": "GNews",
                "key": k,
                "index": idx + 1,
                "total": len(gkeys),
            }

    # 2. Check AI Providers (Groq, Gemini, etc.)
    ai_configs = config_storage.get_all_ai_configs()
    groq_count = 0
    gemini_count = 0
    for item in ai_configs:
        prov = item.get("llm_provider", "Unknown")
        keys = item.get("keys") or []
        if prov.lower() == "groq":
            groq_count = len(keys)
        elif prov.lower() == "gemini":
            gemini_count = len(keys)
        for idx, k in enumerate(keys):
            k_clean = str(k).strip().lower()
            if clean_cand == k_clean or clean_cand in k_clean:
                return {
                    "found": True,
                    "provider": prov.title(),
                    "key": k,
                    "index": idx + 1,
                    "total": len(keys),
                }

    # 3. Check Voice Models (ElevenLabs)
    vkeys = (config_storage.get_voice_keys("elevenlabs") or {}).get("keys", [])
    for idx, k in enumerate(vkeys):
        k_clean = str(k).strip().lower()
        if clean_cand == k_clean or clean_cand in k_clean:
            return {
                "found": True,
                "provider": "ElevenLabs",
                "key": k,
                "index": idx + 1,
                "total": len(vkeys),
            }

    # 4. Check Weather Config
    try:
        wcfg = config_storage.get_configuration("weather_config") or {}
        wkey = wcfg.get("api_key")
        if wkey and (clean_cand == str(wkey).strip().lower() or clean_cand in str(wkey).strip().lower()):
            return {
                "found": True,
                "provider": "OpenWeather",
                "key": wkey,
                "index": 1,
                "total": 1,
            }
    except Exception:
        pass

    return {
        "found": False,
        "key": candidate_key,
        "counts": {
            "GNews": len(gkeys),
            "Groq": groq_count or len(config_storage.get_ai_config("groq").get("keys", [])),
            "Gemini": gemini_count or len(config_storage.get_ai_config("gemini").get("keys", [])),
            "ElevenLabs": len(vkeys),
        }
    }


def _extract_key_and_provider(
    query: str,
    chat_history: Optional[List[Dict[str, Any]]] = None
) -> Tuple[Optional[str], Optional[str]]:
    """
    Robustly extracts candidate API key and provider from natural language query.
    Supports single/double quotes, MD5/SHA hex hashes, standard vendor prefixes,
    and conversational context.
    """
    KNOWN_PROVIDERS = {
        "gnews": "gnews", "news": "gnews",
        "groq": "groq",
        "gemini": "gemini", "google": "gemini",
        "elevenlabs": "elevenlabs", "eleven_labs": "elevenlabs", "voice": "elevenlabs",
        "openweather": "openweather", "weather": "openweather",
    }

    q = query.strip()
    q_lower = q.lower()

    # 1. Candidate key extraction
    cand_key = None
    # a. Quoted token of length >= 16
    q_match = re.search(r"['\"`]([a-zA-Z0-9_\-\.\:\+]{16,})['\"`]", q)
    if q_match:
        cand_key = q_match.group(1).strip()

    # b. Known vendor key prefixes or 32-64 char hex hashes (e.g. GNews MD5 hash)
    if not cand_key:
        prefix_match = re.search(r'\b(gsk_[a-zA-Z0-9_\-]{20,}|AIzaSy[a-zA-Z0-9_\-]{20,}|sk_[a-zA-Z0-9_\-]{20,}|[a-fA-F0-9]{32,64})\b', q)
        if prefix_match:
            cand_key = prefix_match.group(1).strip()

    # c. Trailing token after key/to/=/is/in/for
    if not cand_key:
        token_match = re.search(r'\b(?:key|to|=|:|is|in|for)\s*[\'"`]?([a-zA-Z0-9_\-\.\:\+]{16,})[\'"`]?', q, re.IGNORECASE)
        if token_match:
            cand_key = token_match.group(1).strip()

    # 2. Provider extraction
    provider = None
    for prov_name, canonical in KNOWN_PROVIDERS.items():
        if re.search(r'\b' + re.escape(prov_name) + r'\b', q_lower):
            provider = canonical
            break

    # If provider wasn't found in current query, check chat history
    if not provider and chat_history:
        for turn in reversed(chat_history[-3:]):
            content = str(turn.get("content") or turn.get("user") or turn.get("ai") or "").lower()
            for prov_name, canonical in KNOWN_PROVIDERS.items():
                if re.search(r'\b' + re.escape(prov_name) + r'\b', content):
                    provider = canonical
                    break
            if provider:
                break

    # Auto-detect provider from candidate key prefix if still not determined
    if not provider and cand_key:
        if cand_key.startswith("AIzaSy"):
            provider = "gemini"
        elif cand_key.startswith("gsk_"):
            provider = "groq"
        elif cand_key.startswith("sk_"):
            provider = "elevenlabs"

    return provider, cand_key


def handle_api_key_op(
    query: str,
    tool_params: Optional[Dict[str, Any]] = None,
    chat_history: Optional[List[Dict[str, Any]]] = None
) -> str:
    """
    Executes API key retrieval, additions, updates, verification, and priority configuration:
      - Verify whether a specific API key exists in Vault (instant DB verification)
      - List all configured keys across LLM, Voice, and News providers with secure masking
      - Update or add an API key for Gemini, Groq, OpenWeather, GNews, ElevenLabs
      - Remove an API key
      - View or reorder AI provider failover priorities
    """
    q = query.strip()
    q_lower = q.lower()

    import config_storage
    config_storage.init_config_storage()
    from config import CONFIG

    # 1. Check for AI priorities update
    pri_update_match = re.search(r'\b(?:set|change|update)\s+ai\s+priorit(?:y|ies)\s+(?:to\s+)?([a-zA-Z0-9_,\s]+)\b', q_lower)
    if pri_update_match:
        current_priorities = config_storage.get_ai_priorities()
        raw_list = pri_update_match.group(1).replace(",", " ").split()
        valid_providers = ("groq", "gemini")
        cleaned_priorities = []
        for p in raw_list:
            p_clean = p.strip().lower()
            if p_clean in valid_providers and p_clean not in cleaned_priorities:
                cleaned_priorities.append(p_clean)
        for p in current_priorities:
            if p not in cleaned_priorities:
                cleaned_priorities.append(p)
        if cleaned_priorities:
            config_storage.update_ai_priorities(cleaned_priorities)
            CONFIG.ai_priorities = cleaned_priorities
            CONFIG.active_provider = cleaned_priorities[0]
            return f"✅ **AI Priorities Updated**: Failover Order: `{' -> '.join(cleaned_priorities)}`. Active AI Provider set to **{cleaned_priorities[0]}**."

    if any(w in q_lower for w in ("what are the ai priorities", "show ai priorities", "ai priority order")):
        pris = config_storage.get_ai_priorities()
        return f"⚡ **Current AI Failover Priority Order**: `{' -> '.join(pris)}` (Active Provider: **{CONFIG.get_active_provider()}**)."

    # 2. Check for Key Presence / Verification
    op_action = (tool_params or {}).get("op_action")
    is_check_intent = (
        op_action == "check"
        or bool(re.search(r'\b(is|check|does|verify|find|search|do\s+we\s+have)\b.*\b(present|preset|in\s+vault|configured|saved|exist|exists|stored)\b', q_lower))
        or bool(re.search(r'\b(is|check|verify)\s+(?:this\s+)?key\b', q_lower))
        or any(w in q_lower for w in ("is this key present", "check if this key is preset", "check if this key is present", "is this key configured"))
        or (bool(re.search(r"['\"`]([a-zA-Z0-9_\-\.\:\+]{16,})['\"`]", q)) and any(w in q_lower for w in ("preset", "present", "check", "this")))
    )
    if is_check_intent and not any(w in q_lower for w in ("add", "insert", "store", "save", "update", "delete", "remove", "clear")):
        _, cand_key = _extract_key_and_provider(q, chat_history)
        if not cand_key:
            m = re.search(r"['\"`]([a-zA-Z0-9_\-\.\:\+]{10,})['\"`]", q)
            if m:
                cand_key = m.group(1).strip()
            else:
                m2 = re.search(r'\b([a-zA-Z0-9_\-\.\:\+]{16,})\b', q)
                if m2:
                    cand_key = m2.group(1).strip()

        if not cand_key:
            return "🔑 Please provide the API key you would like to check (e.g., `check if key <YOUR_KEY> is present in vault`)."

        presence_res = _check_key_presence_in_vault(cand_key)
        masked_cand = _mask_key(cand_key)
        if presence_res.get("found"):
            prov_name = presence_res.get("provider", "Vault")
            idx = presence_res.get("index", 1)
            total = presence_res.get("total", 1)
            return (
                f"🔍 **API Key Verified: Present in Vault!**\n\n"
                f"- **Provider**: **{prov_name}**\n"
                f"- **Key**: `{_mask_key(presence_res.get('key'))}`\n"
                f"- **Slot**: Key #{idx} of {total}\n"
                f"- **Status**: 🟢 Active and configured in Vault."
            )
        else:
            counts = presence_res.get("counts") or {}
            counts_str = ", ".join([f"**{p}** ({c} keys)" for p, c in counts.items()])
            return (
                f"❌ **API Key Not Found in Vault**\n\n"
                f"- The key `{masked_cand}` is **not present** in the Vault database.\n"
                f"- **Checked Providers**: {counts_str or 'GNews, Groq, Gemini, ElevenLabs'}."
            )

    # 3. Check for update / set / add API key action
    is_add_action = (
        op_action == "update"
        or bool(re.search(r'\b(add|set|update|change|store|save|configure|insert|put)\b', q_lower))
    )
    if is_add_action:
        provider, new_key = _extract_key_and_provider(q, chat_history)

        if provider and new_key:
            masked = _mask_key(new_key)
            if provider == "gnews":
                config_storage.update_gnews_config(add_keys=[new_key])
                CONFIG.fetch_from_vault()
                gn = config_storage.get_gnews_config() or {}
                total = len(gn.get("keys", []))
                return f"✅ **GNews API Key Successfully Added & Stored in Vault**!\n- Key: `{masked}`\n- Total Keys for GNews: **{total}**\n- State: 🟢 Active in Vault."
            elif provider in ("gemini", "groq"):
                config_storage.update_ai_config(
                    provider=provider,
                    add_keys=[new_key],
                    create_if_missing=True,
                )
                CONFIG.fetch_from_vault()
                total = len(CONFIG.get_provider_config(provider).get("keys", []))
                return f"✅ **API Key Successfully Added & Configured** for provider **{provider.title()}**!\n- Key: `{masked}`\n- Total Keys for {provider.title()}: **{total}**\n- State: 🟢 Ready for inference."
            elif provider == "elevenlabs":
                config_storage.update_voice_model(provider="elevenlabs", add_keys=[new_key])
                CONFIG.fetch_from_vault()
                total = len(config_storage.get_voice_keys("elevenlabs").get("keys", []))
                return f"✅ **ElevenLabs Voice API Key Successfully Added & Stored in Vault**!\n- Key: `{masked}`\n- Total Keys for ElevenLabs: **{total}**\n- State: 🟢 Active in Vault."
            elif provider == "openweather":
                config_storage.update_configuration("weather_config", {"api_key": new_key})
                CONFIG.fetch_from_vault()
                return f"✅ **Weather API Key Successfully Configured in Vault**!\n- Key: `{masked}`\n- State: 🟢 Active."

        elif new_key and not provider:
            masked = _mask_key(new_key)
            return (
                f"🔑 I identified the key `{masked}`, but please specify which provider to add it to:\n\n"
                f"- **GNews**: `add this key in gnews '{new_key}'`\n"
                f"- **Groq**: `add this key in groq '{new_key}'`\n"
                f"- **Gemini**: `add this key in gemini '{new_key}'`\n"
                f"- **ElevenLabs**: `add this key in elevenlabs '{new_key}'`"
            )

        # If user wants to add/update but hasn't provided key value
        if any(w in q_lower for w in ("elevenlabs", "eleven labs", "voice")):
            return (
                "🔑 I can add and activate your **ElevenLabs** voice API key directly in Vault!\n\n"
                "Please provide your key using this format:\n"
                "`add elevenlabs key <YOUR_KEY>`\n\n"
                "*(e.g., `add elevenlabs key sk_...`)*"
            )
        elif "gemini" in q_lower:
            return (
                "🔑 I can add and activate your **Gemini** API key directly in Vault!\n\n"
                "Please provide your key using this format:\n"
                "`add gemini key <YOUR_KEY>`\n\n"
                "*(e.g., `add gemini key AIzaSy...`)*"
            )
        elif "groq" in q_lower:
            return (
                "🔑 I can add and activate your **Groq** API key directly in Vault!\n\n"
                "Please provide your key using this format:\n"
                "`add groq key <YOUR_KEY>`\n\n"
                "*(e.g., `add groq key gsk_...`)*"
            )
        elif any(w in q_lower for w in ("gnews", "news")):
            return (
                "🔑 I can add and activate your **GNews** API key directly in Vault!\n\n"
                "Please provide your key using this format:\n"
                "`add gnews key <YOUR_KEY>`\n\n"
                "*(e.g., `add this key in gnews '...'`)*"
            )
        else:
            return (
                "🔑 I can add and configure your API keys directly here in chat!\n\n"
                "Simply provide the key in one of the following formats:\n"
                "- **GNews**: `add this key in gnews '<YOUR_KEY>'`\n"
                "- **Groq**: `add groq key <YOUR_KEY>`\n"
                "- **Gemini**: `add gemini key <YOUR_KEY>`\n"
                "- **ElevenLabs**: `add elevenlabs key <YOUR_KEY>`\n"
                "- **OpenWeather**: `add weather key <YOUR_KEY>`\n\n"
                "Once provided, your key will be securely stored in Vault's encrypted database and activated immediately.\n\n"
                "You can also view your currently configured keys anytime with **\"What API keys do I have?\"**."
            )

    # 3. Check for remove / delete / clear API key action
    remove_match = re.search(r'\b(?:remove|delete|clear)\s+(?:my\s+)?([a-zA-Z0-9_\-]+)\s+(?:api\s+)?key\b', q_lower)
    if remove_match:
        prov = remove_match.group(1).lower().strip()
        if prov in ("gemini", "groq"):
            config_storage.delete_ai_config(prov)
            CONFIG.fetch_from_vault()
            return f"🗑️ **Cleared all configured API keys** for provider **{prov.title()}** from Vault."
        elif prov in ("gnews", "news"):
            config_storage.delete_gnews_config()
            return f"🗑️ **Cleared GNews API key** configuration."
        elif prov in ("elevenlabs", "voice"):
            config_storage.delete_voice_model("elevenlabs")
            return f"🗑️ **Cleared ElevenLabs API keys** from Vault."

    # 4. Check for targeted count queries (e.g., "how many ElevenLabs keys we have" or "how manys gnews keys are present")
    is_count_query = bool(re.search(r'\b(how\s+manys?|count|number\s+of)\b', q_lower))
    if is_count_query:
        if any(w in q_lower for w in ("elevenlabs", "eleven labs", "eleven_labs", "voice")):
            vkeys = config_storage.get_voice_keys("elevenlabs").get("keys") or []
            return f"We have **{len(vkeys)}** ElevenLabs keys configured in Vault."
        elif "groq" in q_lower:
            gcfg = config_storage.get_ai_config("groq") or {}
            gkeys = gcfg.get("keys", [])
            return f"We have **{len(gkeys)}** Groq keys configured in Vault."
        elif any(w in q_lower for w in ("gemini", "google")):
            gemcfg = config_storage.get_ai_config("gemini") or {}
            gemkeys = gemcfg.get("keys", [])
            return f"We have **{len(gemkeys)}** Gemini keys configured in Vault."
        elif any(w in q_lower for w in ("gnews", "news")):
            gnkeys = (config_storage.get_gnews_config() or {}).get("keys", [])
            return f"We have **{len(gnkeys)}** GNews keys configured in Vault."
        elif any(w in q_lower for w in ("total", "all", "keys")):
            ai_configs = config_storage.get_all_ai_configs()
            total_ai = sum(len(item.get("keys") or []) for item in ai_configs)
            gnews_count = len((config_storage.get_gnews_config() or {}).get("keys") or [])
            voice_count = len((config_storage.get_voice_keys("elevenlabs") or {}).get("keys") or [])
            return f"We have **{total_ai + gnews_count + voice_count}** total API keys configured in Vault."

    # 5. Check for targeted provider status inquiries
    is_all_overview = any(w in q_lower for w in ("all", "table", "everything", "overview", "what api keys do i have", "show all keys", "list all keys", "all keys", "credentials", "configured api keys"))
    if not is_all_overview:
        if any(w in q_lower for w in ("elevenlabs", "eleven labs", "eleven_labs", "voice key", "voice keys")):
            vkeys = config_storage.get_voice_keys("elevenlabs").get("keys") or []
            vprev = f"`{_mask_key(vkeys[0])}`" if vkeys else "*No key set*"
            status = "🟢 Active" if vkeys else "⚪ Standby (STT Fallback Only)"
            return f"**ElevenLabs Keys**: **{len(vkeys)}** configured (Preview: {vprev}, Status: {status})."
        elif "groq" in q_lower:
            gcfg = config_storage.get_ai_config("groq") or {}
            gkeys = gcfg.get("keys", [])
            curr = gcfg.get("current_key", 0)
            previews = ", ".join([f"`{_mask_key(k)}`" for k in gkeys[:3]]) if gkeys else "*No keys set*"
            status = "🟢 Active" if (CONFIG.get_active_provider() or "").lower() == "groq" else "⚪ Standby"
            return f"**Groq Keys**: **{len(gkeys)}** configured (Active: #{curr+1 if gkeys else 0}, Previews: {previews}, Status: {status})."
        elif any(w in q_lower for w in ("gemini", "google key", "google keys")):
            gemcfg = config_storage.get_ai_config("gemini") or {}
            gemkeys = gemcfg.get("keys", [])
            curr = gemcfg.get("current_key", 0)
            previews = ", ".join([f"`{_mask_key(k)}`" for k in gemkeys[:3]]) if gemkeys else "*No keys set*"
            status = "🟢 Active" if (CONFIG.get_active_provider() or "").lower() == "gemini" else "⚪ Standby"
            return f"**Gemini Keys**: **{len(gemkeys)}** configured (Active: #{curr+1 if gemkeys else 0}, Previews: {previews}, Status: {status})."
        elif any(w in q_lower for w in ("gnews", "news key", "news keys")):
            gn = config_storage.get_gnews_config() or {}
            gnkeys = gn.get("keys", [])
            gprev = f"`{_mask_key(gnkeys[0])}`" if gnkeys else "*No key set*"
            return f"**GNews Keys**: **{len(gnkeys)}** configured (Preview: {gprev}, Status: {'🟢 Active' if gnkeys else '⚪ Optional'})."
        elif any(term in q_lower for term in ("active provider", "current provider", "active ai provider", "which provider is active")):
            priorities = config_storage.get_ai_priorities()
            active_prov = CONFIG.get_active_provider() or (priorities[0] if priorities else "None")
            return f"The active AI provider is **{active_prov.title()}**."
        elif any(term in q_lower for term in ("failover order", "failover priority", "ai priorities", "priority order", "failover")):
            priorities = config_storage.get_ai_priorities()
            return f"The AI provider failover order is: `{' -> '.join(priorities)}`."

    # 6. Default: List / View all configured API keys with secure masking (overview table only)
    ai_configs = config_storage.get_all_ai_configs()
    priorities = config_storage.get_ai_priorities()
    active_prov = CONFIG.get_active_provider() or (priorities[0] if priorities else "None")

    lines = [
        "### 🔐 Configured API Keys & Credentials",
        "",
        f"**Active AI Provider**: **{active_prov.title()}** | **Failover Order**: `{' -> '.join(priorities)}`",
        "",
        "| Provider | Total Keys | Active Index | Key Previews | Status |",
        "| :--- | :---: | :---: | :--- | :---: |",
    ]

    for item in ai_configs:
        prov = item.get("llm_provider", "Unknown").lower()
        keys = item.get("keys") or []
        curr = item.get("current_key", 0)
        status_badge = "🟢 Active" if prov == active_prov.lower() else "⚪ Standby"
        if keys:
            previews = ", ".join([f"`{_mask_key(k)}`" for k in keys[:3]])
            if len(keys) > 3:
                previews += f" *(+{len(keys) - 3} more)*"
        else:
            previews = "*No keys set*"
            status_badge = "🔴 Unconfigured"

        lines.append(f"| **{prov.title()}** | {len(keys)} | #{curr + 1 if keys else 0} | {previews} | {status_badge} |")

    # Add GNews and Voice Keys
    gnews = config_storage.get_gnews_config()
    gkeys = gnews.get("keys") or []
    gnews_prev = f"`{_mask_key(gkeys[0])}`" if gkeys else "*No key set*"
    lines.append(f"| **GNews** | {len(gkeys)} | #{gnews.get('current_key', 0) + 1 if gkeys else 0} | {gnews_prev} | {'🟢 Active' if gkeys else '⚪ Optional'} |")

    vkeys = config_storage.get_voice_keys("elevenlabs").get("keys") or []
    vprev = f"`{_mask_key(vkeys[0])}`" if vkeys else "*No key set*"
    lines.append(f"| **ElevenLabs** | {len(vkeys)} | - | {vprev} | {'🟢 Active' if vkeys else '⚪ Standby (STT Fallback Only)'} |")

    return "\n".join(lines)

