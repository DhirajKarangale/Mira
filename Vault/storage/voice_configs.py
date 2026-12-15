from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from . import db
from .db import init_config_storage, save_config_storage
from .env_sync import sync_env_keys

logger = logging.getLogger("mira.vault.config_storage")


def _seed_default_voice_models() -> None:
    if db._DB_CONN is None:
        return
    exists = db._DB_CONN.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='voice_models'").fetchone()[0]
    if not exists:
        return
    default_providers = ['elevenlabs']
    for provider in default_providers:
        cursor = db._DB_CONN.execute('SELECT count(*) FROM voice_models WHERE LOWER(provider) = LOWER(?)', (provider,))
        if cursor.fetchone()[0] == 0:
            logger.info(f"Seeding default voice model provider: '{provider}'")
            db._DB_CONN.execute("INSERT INTO voice_models (provider, total_keys, current_key, keys) VALUES (?, 0, 0, '[]')", (provider,))
    db._DB_CONN.commit()


def get_all_voice_providers() -> List[str]:
    if db._DB_CONN is None:
        init_config_storage()
    cursor = db._DB_CONN.execute('SELECT provider FROM voice_models ORDER BY id ASC')
    rows = cursor.fetchall()
    return [row[0] for row in rows]

def get_all_voice_models() -> List[Dict[str, Any]]:
    if db._DB_CONN is None:
        init_config_storage()
    sync_env_keys(force=False)
    cursor = db._DB_CONN.execute('SELECT id, provider, total_keys, current_key, keys FROM voice_models ORDER BY id ASC')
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
        results.append({
            'id': row[0],
            'provider': row[1],
            'total_keys': int(row[2]) if row[2] is not None else 0,
            'current_key': int(row[3]) if row[3] is not None else 0,
            'keys': [str(k) for k in keys_list]
        })
    return results

def get_voice_model(provider: str) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    sync_env_keys(force=False)
    clean_provider = provider.strip()
    if not clean_provider:
        raise ValueError('Provider name cannot be empty')
    cursor = db._DB_CONN.execute('SELECT id, provider, total_keys, current_key, keys FROM voice_models WHERE LOWER(provider) = LOWER(?)', (clean_provider,))
    row = cursor.fetchone()
    if not row:
        raise KeyError(f"Voice model for provider '{provider}' not found in Vault.")
    raw_keys = row[4]
    try:
        keys_list = json.loads(raw_keys) if raw_keys else []
        if not isinstance(keys_list, list):
            keys_list = []
    except Exception:
        keys_list = []
    return {
        'id': row[0],
        'provider': row[1],
        'total_keys': int(row[2]) if row[2] is not None else 0,
        'current_key': int(row[3]) if row[3] is not None else 0,
        'keys': [str(k) for k in keys_list]
    }

def update_voice_model(
    provider: str,
    *,
    keys: Optional[List[str]] = None,
    add_keys: Optional[List[str]] = None,
    remove_keys: Optional[List[str]] = None,
    current_key: Optional[int] = None,
    total_keys: Optional[int] = None,
    create_if_missing: bool = True
) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    clean_provider = provider.strip()
    if not clean_provider:
        raise ValueError('Provider name cannot be empty')
    cursor = db._DB_CONN.execute('SELECT id, provider, total_keys, current_key, keys FROM voice_models WHERE LOWER(provider) = LOWER(?)', (clean_provider,))
    row = cursor.fetchone()
    if not row:
        if not create_if_missing:
            raise KeyError(f"Voice model for provider '{provider}' not found in Vault.")
        db._DB_CONN.execute("INSERT INTO voice_models (provider, total_keys, current_key, keys) VALUES (?, 0, 0, '[]')", (clean_provider,))
        db._DB_CONN.commit()
        cursor = db._DB_CONN.execute('SELECT id, provider, total_keys, current_key, keys FROM voice_models WHERE LOWER(provider) = LOWER(?)', (clean_provider,))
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
    db._DB_CONN.execute('UPDATE voice_models SET total_keys = ?, current_key = ?, keys = ? WHERE id = ?', (computed_total, current_key_idx, json_keys, row_id))
    db._DB_CONN.commit()
    save_config_storage()
    logger.info(f"Updated voice model for '{orig_provider}': total_keys={computed_total}, current_key={current_key_idx}, keys={len(keys_list)}")
    return {
        'id': row_id,
        'provider': orig_provider,
        'total_keys': computed_total,
        'current_key': current_key_idx,
        'keys': keys_list
    }

def delete_voice_model(provider: str) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    clean_provider = provider.strip()
    if not clean_provider:
        raise ValueError('Provider name cannot be empty')
    cursor = db._DB_CONN.execute('SELECT id, provider FROM voice_models WHERE LOWER(provider) = LOWER(?)', (clean_provider,))
    row = cursor.fetchone()
    if not row:
        raise KeyError(f"Voice model for provider '{provider}' not found in Vault.")
    db._DB_CONN.execute('DELETE FROM voice_models WHERE id = ?', (row[0],))
    db._DB_CONN.commit()
    save_config_storage()
    return {'status': 'success', 'message': f"Voice model for provider '{row[1]}' deleted successfully."}

def get_voice_keys(provider: str = 'elevenlabs') -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    clean_provider = (provider or 'elevenlabs').strip()
    try:
        model = get_voice_model(clean_provider)
    except KeyError:
        model = update_voice_model(clean_provider, keys=[], current_key=0, create_if_missing=True)
    return {
        'provider': model.get('provider', clean_provider),
        'keys': model.get('keys', []),
        'current_key': model.get('current_key', 0),
        'total_keys': model.get('total_keys', len(model.get('keys', []))),
    }

def update_voice_current_key(provider: str = 'elevenlabs', current_key: int = 0) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    clean_provider = (provider or 'elevenlabs').strip()
    return update_voice_model(clean_provider, current_key=current_key, create_if_missing=True)

def get_voice_config() -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    cols = [col[1].lower() for col in db._DB_CONN.execute("PRAGMA table_info(voice_config)").fetchall()]
    if 'voice_model_id' not in cols:
        try:
            db._DB_CONN.execute("ALTER TABLE voice_config ADD COLUMN voice_model_id TEXT DEFAULT ''")
            db._DB_CONN.commit()
        except Exception:
            pass
    cursor = db._DB_CONN.execute("SELECT mic_auto_start, voice_enable_master, voice_enable_while_typing, voice_model_id FROM voice_config LIMIT 1")
    row = cursor.fetchone()
    if not row:
        db._DB_CONN.execute("INSERT INTO voice_config DEFAULT VALUES")
        db._DB_CONN.commit()
        cursor = db._DB_CONN.execute("SELECT mic_auto_start, voice_enable_master, voice_enable_while_typing, voice_model_id FROM voice_config LIMIT 1")
        row = cursor.fetchone()
    return {
        'mic_auto_start': bool(row[0]) if row and row[0] is not None else False,
        'voice_enable_master': bool(row[1]) if row and row[1] is not None else False,
        'voice_enable_while_typing': bool(row[2]) if row and row[2] is not None else False,
        'voice_model_id': str(row[3]) if row and len(row) > 3 and row[3] is not None else '',
    }

def update_voice_config(updates: Dict[str, Any]) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    current = get_voice_config()
    mic_auto_start = updates.get('mic_auto_start', current['mic_auto_start'])
    voice_enable_master = updates.get('voice_enable_master', current['voice_enable_master'])
    voice_enable_while_typing = updates.get('voice_enable_while_typing', current['voice_enable_while_typing'])
    raw_model_id = updates.get('voice_model_id', current.get('voice_model_id', ''))
    voice_model_id = str(raw_model_id).strip() if raw_model_id is not None else ''

    # Requirement 4: If voice_enable_master is disabled, voice_enable_while_typing is automatically disabled
    if not voice_enable_master:
        voice_enable_while_typing = False

    db._DB_CONN.execute(
        "UPDATE voice_config SET mic_auto_start = ?, voice_enable_master = ?, voice_enable_while_typing = ?, voice_model_id = ? WHERE id = (SELECT id FROM voice_config LIMIT 1)",
        (1 if mic_auto_start else 0, 1 if voice_enable_master else 0, 1 if voice_enable_while_typing else 0, voice_model_id)
    )
    db._DB_CONN.commit()
    save_config_storage()
    logger.info(f"Updated voice_config: mic_auto_start={mic_auto_start}, voice_enable_master={voice_enable_master}, voice_enable_while_typing={voice_enable_while_typing}, voice_model_id={voice_model_id[:25]}")
    return get_voice_config()

