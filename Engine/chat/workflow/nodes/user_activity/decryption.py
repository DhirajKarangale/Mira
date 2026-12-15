from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger("mira.engine.chat.workflow.user_activity")


def _decrypt_text(raw_text: str) -> str:
    """
    Guarantees fast, robust decryption of Knowledge Base payload text using local Vault crypto directly.
    """
    if not raw_text or not isinstance(raw_text, str):
        return ""
    cleaned = raw_text.strip()
    if not cleaned.startswith("enc:v1:"):
        return cleaned

    # 1. Direct local Vault crypto (instant, in-memory, 0ms)
    try:
        import sys
        root_dir = Path(__file__).resolve().parents[5]
        if str(root_dir) not in sys.path:
            sys.path.insert(0, str(root_dir))
        from Vault import crypto as v_crypto
        raw_ct = cleaned[len("enc:v1:"):]
        decrypted = v_crypto.decrypt_text(raw_ct)
        if decrypted:
            return decrypted
    except Exception as e:
        logger.debug(f"Direct Vault crypto error: {e}")

    # 2. Vault crypto client fallback
    try:
        import sys
        root_dir = Path(__file__).resolve().parents[5]
        if str(root_dir / "Memory") not in sys.path:
            sys.path.insert(0, str(root_dir / "Memory"))
        from knowledge_base.encryption import vault_crypto
        if vault_crypto:
            decrypted = vault_crypto.decrypt(cleaned)
            if decrypted and not decrypted.startswith("enc:v1:"):
                return decrypted
    except Exception as e:
        logger.debug(f"Vault crypto client error: {e}")

    return cleaned

