from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional
import uuid

from . import db
from .db import init_config_storage, save_config_storage
from .env_sync import sync_env_keys

logger = logging.getLogger("mira.vault.config_storage")


def _seed_default_gnews_config() -> None:
    if db._DB_CONN is None:
        return
    exists = db._DB_CONN.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='gnews_config'").fetchone()[0]
    if not exists:
        return
    cursor = db._DB_CONN.execute("SELECT count(*) FROM gnews_config")
    if cursor.fetchone()[0] == 0:
        new_id = str(uuid.uuid4())
        logger.info(f"Seeding default GNews config with ID: '{new_id}'")
        db._DB_CONN.execute("INSERT INTO gnews_config (id, current_key, keys) VALUES (?, 0, '[]')", (new_id,))
        db._DB_CONN.commit()


def get_gnews_config() -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    sync_env_keys(force=False)
    cursor = db._DB_CONN.execute("SELECT id, current_key, keys FROM gnews_config LIMIT 1")
    row = cursor.fetchone()
    if not row:
        new_id = str(uuid.uuid4())
        db._DB_CONN.execute("INSERT INTO gnews_config (id, current_key, keys) VALUES (?, 0, '[]')", (new_id,))
        db._DB_CONN.commit()
        save_config_storage()
        return {
            "id": new_id,
            "total_keys": 0,
            "current_key": 0,
            "keys": []
        }
    row_id, current_key_idx, raw_keys = row
    try:
        keys_list = json.loads(raw_keys) if raw_keys else []
        if not isinstance(keys_list, list):
            keys_list = []
    except Exception:
        keys_list = []
    keys_list = [str(k) for k in keys_list]
    current_key_idx = int(current_key_idx) if current_key_idx is not None else 0
    return {
        "id": str(row_id),
        "total_keys": len(keys_list),
        "current_key": current_key_idx,
        "keys": keys_list
    }

def update_gnews_config(
    *,
    keys: Optional[List[str]] = None,
    add_keys: Optional[List[str]] = None,
    remove_keys: Optional[List[str]] = None,
    current_key: Optional[int] = None,
    total_keys: Optional[int] = None,
) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    cursor = db._DB_CONN.execute("SELECT id, current_key, keys FROM gnews_config LIMIT 1")
    row = cursor.fetchone()
    if not row:
        row_id = str(uuid.uuid4())
        db._DB_CONN.execute("INSERT INTO gnews_config (id, current_key, keys) VALUES (?, 0, '[]')", (row_id,))
        db._DB_CONN.commit()
        current_key_idx = 0
        keys_list = []
    else:
        row_id, current_key_idx, raw_keys = row
        try:
            keys_list = json.loads(raw_keys) if raw_keys else []
            if not isinstance(keys_list, list):
                keys_list = []
        except Exception:
            keys_list = []

    if keys is not None:
        keys_list = [str(k).strip() for k in keys if str(k).strip()]

    if add_keys:
        for k in add_keys:
            cleaned_k = str(k).strip()
            if cleaned_k and cleaned_k not in keys_list:
                keys_list.append(cleaned_k)

    if remove_keys:
        remove_set = {str(k).strip() for k in remove_keys if str(k).strip()}
        keys_list = [k for k in keys_list if k not in remove_set]

    computed_total = len(keys_list)

    # Validate selected index against number of configured keys
    if current_key is not None:
        if current_key < 0:
            raise ValueError(f"Current key index cannot be negative (got {current_key}).")
        if computed_total == 0:
            if current_key != 0:
                raise ValueError(f"Current key index {current_key} is invalid. No keys are configured.")
            target_current_key = 0
        else:
            if current_key >= computed_total:
                raise ValueError(
                    f"Current key index {current_key} is out of bounds. Must be between 0 and {computed_total - 1}."
                )
            target_current_key = current_key
    else:
        if computed_total == 0:
            target_current_key = 0
        elif current_key_idx >= computed_total:
            target_current_key = max(0, computed_total - 1)
        elif current_key_idx < 0:
            target_current_key = 0
        else:
            target_current_key = current_key_idx

    json_keys = json.dumps(keys_list)
    db._DB_CONN.execute(
        "UPDATE gnews_config SET current_key = ?, keys = ? WHERE id = ?",
        (target_current_key, json_keys, str(row_id))
    )
    db._DB_CONN.commit()
    save_config_storage()
    logger.info(f"Updated GNews config: total_keys={computed_total}, current_key={target_current_key}, id={row_id}")
    return {
        "id": str(row_id),
        "total_keys": computed_total,
        "current_key": target_current_key,
        "keys": keys_list
    }

def delete_gnews_config() -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    cursor = db._DB_CONN.execute("SELECT id FROM gnews_config LIMIT 1")
    row = cursor.fetchone()
    if not row:
        row_id = str(uuid.uuid4())
        db._DB_CONN.execute("INSERT INTO gnews_config (id, current_key, keys) VALUES (?, 0, '[]')", (row_id,))
    else:
        row_id = row[0]
        db._DB_CONN.execute("UPDATE gnews_config SET current_key = 0, keys = '[]' WHERE id = ?", (row_id,))
    db._DB_CONN.commit()
    save_config_storage()
    logger.info("Cleared GNews config keys in Vault")
    return {"status": "success", "message": "GNews configuration keys cleared successfully."}


