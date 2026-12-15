from __future__ import annotations

import logging

import requests

from vault_logger import log

logger = logging.getLogger("mira.engine.chat.workflow.news_tool")


def update_vault_active_key(new_index: int) -> bool:
    """Updates active GNews key index in Vault to persist key rotation on failover."""
    try:
        from config import VAULT_URL, get_service_url
        vault_url = VAULT_URL or get_service_url("vault")
        if vault_url:
            resp = requests.post(
                f"{vault_url.rstrip('/')}/news/config",
                json={"current_key": new_index},
                timeout=1.5,
            )
            if resp.status_code == 200:
                log(f"[GNews] Persisted active key rotation (index {new_index}) to Vault API.")
                return True
    except Exception as e:
        logger.debug(f"[GNews] Failed updating active key via Vault API: {e}")

    try:
        import sys
        from pathlib import Path
        vault_dir = Path(__file__).resolve().parents[5] / "Vault"
        if str(vault_dir) not in sys.path:
            sys.path.append(str(vault_dir))
        import config_storage
        config_storage.init_config_storage()
        config_storage.update_gnews_config(current_key=new_index)
        log(f"[GNews] Persisted active key rotation (index {new_index}) via direct Vault storage.")
        return True
    except Exception as e:
        logger.debug(f"[GNews] Direct Vault config_storage update failed: {e}")
        return False

