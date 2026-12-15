from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from . import db
from .db import init_config_storage, save_config_storage
from .env_sync import sync_env_keys

logger = logging.getLogger("mira.vault.config_storage")


def _seed_default_ai_configs() -> None:
    if db._DB_CONN is None:
        return
    exists = db._DB_CONN.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='ai_configs'").fetchone()[0]
    if not exists:
        return
    default_providers = ['groq', 'gemini']
    for provider in default_providers:
        cursor = db._DB_CONN.execute('SELECT count(*) FROM ai_configs WHERE LOWER(llm_provider) = LOWER(?)', (provider,))
        if cursor.fetchone()[0] == 0:
            logger.info(f"Seeding default AI config provider: '{provider}'")
            db._DB_CONN.execute("INSERT INTO ai_configs (llm_provider, total_keys, current_key, keys) VALUES (?, 0, 0, '[]')", (provider,))
    db._DB_CONN.commit()


def get_all_ai_providers() -> List[str]:
    if db._DB_CONN is None:
        init_config_storage()
    cursor = db._DB_CONN.execute('SELECT llm_provider FROM ai_configs ORDER BY id ASC')
    rows = cursor.fetchall()
    return [row[0] for row in rows]

def get_all_ai_configs() -> List[Dict[str, Any]]:
    if db._DB_CONN is None:
        init_config_storage()
    sync_env_keys(force=False)
    cursor = db._DB_CONN.execute('SELECT id, llm_provider, total_keys, current_key, keys FROM ai_configs ORDER BY id ASC')
    rows = cursor.fetchall()
    results: List[Dict[str, Any]] = []
    for row in rows:
        raw_keys = row[4]
        try:
            keys_list = json.loads(raw_keys) if raw_keys else []
            if not isinstance(keys_list, list):
                keys_list = []
        except Exception:
            keys_list = []
        results.append({'id': row[0], 'llm_provider': row[1], 'total_keys': int(row[2]) if row[2] is not None else 0, 'current_key': int(row[3]) if row[3] is not None else 0, 'keys': [str(k) for k in keys_list]})
    return results

def get_ai_config(provider: str) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    sync_env_keys(force=False)
    clean_provider = provider.strip()
    if not clean_provider:
        raise ValueError('Provider name cannot be empty')
    cursor = db._DB_CONN.execute('SELECT id, llm_provider, total_keys, current_key, keys FROM ai_configs WHERE LOWER(llm_provider) = LOWER(?)', (clean_provider,))
    row = cursor.fetchone()
    if not row:
        raise KeyError(f"AI config for provider '{provider}' not found in Vault.")
    raw_keys = row[4]
    try:
        keys_list = json.loads(raw_keys) if raw_keys else []
        if not isinstance(keys_list, list):
            keys_list = []
    except Exception:
        keys_list = []
    return {'id': row[0], 'llm_provider': row[1], 'total_keys': int(row[2]) if row[2] is not None else 0, 'current_key': int(row[3]) if row[3] is not None else 0, 'keys': [str(k) for k in keys_list]}

def update_ai_config(provider: str, *, keys: Optional[List[str]]=None, add_keys: Optional[List[str]]=None, remove_keys: Optional[List[str]]=None, current_key: Optional[int]=None, total_keys: Optional[int]=None, create_if_missing: bool=True) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    clean_provider = provider.strip()
    if not clean_provider:
        raise ValueError('Provider name cannot be empty')
    cursor = db._DB_CONN.execute('SELECT id, llm_provider, total_keys, current_key, keys FROM ai_configs WHERE LOWER(llm_provider) = LOWER(?)', (clean_provider,))
    row = cursor.fetchone()
    if not row:
        if not create_if_missing:
            raise KeyError(f"AI config for provider '{provider}' not found in Vault.")
        db._DB_CONN.execute("INSERT INTO ai_configs (llm_provider, total_keys, current_key, keys) VALUES (?, 0, 0, '[]')", (clean_provider,))
        db._DB_CONN.commit()
        cursor = db._DB_CONN.execute('SELECT id, llm_provider, total_keys, current_key, keys FROM ai_configs WHERE LOWER(llm_provider) = LOWER(?)', (clean_provider,))
        row = cursor.fetchone()
    row_id, orig_provider, current_total_keys, current_key_idx, raw_keys = row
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
    computed_total = len(keys_list) if total_keys is None else max(0, total_keys)
    if current_key is not None:
        if computed_total == 0:
            current_key_idx = 0
        else:
            current_key_idx = max(0, min(current_key, computed_total - 1))
    elif computed_total == 0:
        current_key_idx = 0
    elif current_key_idx >= computed_total:
        current_key_idx = max(0, computed_total - 1)
    elif current_key_idx < 0:
        current_key_idx = 0
    json_keys = json.dumps(keys_list)
    db._DB_CONN.execute('UPDATE ai_configs SET total_keys = ?, current_key = ?, keys = ? WHERE id = ?', (computed_total, current_key_idx, json_keys, row_id))
    db._DB_CONN.commit()
    save_config_storage()
    logger.info(f"Updated AI config for '{orig_provider}': total_keys={computed_total}, current_key={current_key_idx}, keys={len(keys_list)}")
    return {'id': row_id, 'llm_provider': orig_provider, 'total_keys': computed_total, 'current_key': current_key_idx, 'keys': keys_list}

def delete_ai_config(provider: str) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    clean_provider = provider.strip()
    if not clean_provider:
        raise ValueError('Provider name cannot be empty')
    cursor = db._DB_CONN.execute('SELECT id, llm_provider FROM ai_configs WHERE LOWER(llm_provider) = LOWER(?)', (clean_provider,))
    row = cursor.fetchone()
    if not row:
        raise KeyError(f"AI config for provider '{provider}' not found in Vault.")
    db._DB_CONN.execute('DELETE FROM ai_configs WHERE id = ?', (row[0],))
    db._DB_CONN.commit()
    save_config_storage()
    return {'status': 'success', 'message': f"AI config for provider '{row[1]}' deleted successfully."}


def get_ai_priorities() -> List[str]:
    if db._DB_CONN is None:
        init_config_storage()
    all_providers = get_all_ai_providers()
    provider_map = {p.strip().lower(): p for p in all_providers}
    exists = db._DB_CONN.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='ai_priorities'").fetchone()[0]
    if not exists:
        return list(all_providers)
    cursor = db._DB_CONN.execute('SELECT id, priorities FROM ai_priorities LIMIT 1')
    row = cursor.fetchone()
    if not row:
        json_priorities = json.dumps(all_providers)
        db._DB_CONN.execute('INSERT INTO ai_priorities (priorities) VALUES (?)', (json_priorities,))
        db._DB_CONN.commit()
        save_config_storage()
        return list(all_providers)
    row_id, raw_priorities = row
    try:
        parsed = json.loads(raw_priorities) if raw_priorities else []
        if not isinstance(parsed, list):
            parsed = []
    except Exception:
        parsed = []
    reconciled: List[str] = []
    seen = set()
    for item in parsed:
        if isinstance(item, str):
            p_lower = item.strip().lower()
            if p_lower in provider_map and p_lower not in seen:
                reconciled.append(provider_map[p_lower])
                seen.add(p_lower)
    for p in all_providers:
        p_lower = p.strip().lower()
        if p_lower not in seen:
            reconciled.append(provider_map[p_lower])
            seen.add(p_lower)
    if reconciled != parsed:
        db._DB_CONN.execute('UPDATE ai_priorities SET priorities = ? WHERE id = ?', (json.dumps(reconciled), row_id))
        db._DB_CONN.commit()
        save_config_storage()
    return reconciled

def update_ai_priorities(new_priorities: List[str]) -> List[str]:
    if db._DB_CONN is None:
        init_config_storage()
    if not isinstance(new_priorities, list):
        raise ValueError('Priorities must be an array of provider names.')
    all_providers = get_all_ai_providers()
    configured_set = {p.strip().lower() for p in all_providers}
    configured_map = {p.strip().lower(): p for p in all_providers}
    seen = set()
    cleaned_order: List[str] = []
    for item in new_priorities:
        if not isinstance(item, str):
            raise ValueError(f'Invalid item in priorities list: expected string, got {type(item).__name__}')
        clean_name = item.strip()
        name_lower = clean_name.lower()
        if not name_lower:
            raise ValueError('Provider names cannot be empty strings.')
        if name_lower in seen:
            raise ValueError(f"Duplicate provider '{clean_name}' in priorities array. Each provider must appear exactly once.")
        seen.add(name_lower)
        if name_lower not in configured_set:
            raise ValueError(f"Provider '{clean_name}' is not in configured AI providers. Reordering cannot add extra providers.")
        cleaned_order.append(configured_map[name_lower])
    missing = configured_set - seen
    if missing:
        missing_names = [configured_map[m] for m in missing]
        raise ValueError(f"Missing provider(s) in priorities array: {', '.join(missing_names)}. Every configured provider must be included.")
    if len(cleaned_order) != len(all_providers):
        raise ValueError(f'Priorities array must have exactly {len(all_providers)} providers.')
    cursor = db._DB_CONN.execute('SELECT id FROM ai_priorities LIMIT 1')
    row = cursor.fetchone()
    json_val = json.dumps(cleaned_order)
    if row:
        db._DB_CONN.execute('UPDATE ai_priorities SET priorities = ? WHERE id = ?', (json_val, row[0]))
    else:
        db._DB_CONN.execute('INSERT INTO ai_priorities (priorities) VALUES (?)', (json_val,))
    db._DB_CONN.commit()
    save_config_storage()
    logger.info(f'Updated LLM provider priorities: {cleaned_order}')
    return cleaned_order

