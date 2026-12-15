from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

try:
    from .. import config
except ImportError:
    import config

from . import db
from .ai_configs import get_ai_priorities, get_all_ai_configs, get_all_ai_providers
from .daily_suggestions import get_latest_daily_suggestions
from .db import init_config_storage, save_config_storage
from .gnews import get_gnews_config, update_gnews_config
from .voice_configs import (
    get_all_voice_models,
    get_all_voice_providers,
    get_voice_config,
    update_voice_config,
    update_voice_model,
)
from .workers import get_engine_workers, update_engine_workers

logger = logging.getLogger("mira.vault.config_storage")


def get_configuration(key: str) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    normalized_key = key.strip().lower().replace('-', '_')
    if normalized_key == 'redis':
        normalized_key = 'message_broker'
    elif normalized_key in ('user', 'users'):
        normalized_key = 'user_details'
    elif normalized_key in ('ai', 'ai_config', 'ai_configs', 'llm'):
        return {'providers': get_all_ai_providers(), 'priorities': get_ai_priorities(), 'configs': get_all_ai_configs()}
    elif normalized_key in ('voice_models', 'voice_model', 'voice_key', 'voice_keys'):
        return {'providers': get_all_voice_providers(), 'configs': get_all_voice_models()}
    elif normalized_key in ('voice', 'voice_config', 'voice_settings'):
        return get_voice_config()
    elif normalized_key in ('gnews', 'gnews_config', 'gnews_configs', 'news', 'news_config'):
        return get_gnews_config()
    elif normalized_key in ('priorities', 'ai_priorities', 'llm_priorities'):
        return {'priorities': get_ai_priorities()}
    elif normalized_key in ('engine', 'engine_workers', 'workers'):
        return get_engine_workers()
    elif normalized_key in ('system', 'system_storage', 'storage'):
        return {'system_storage_path': str(config.SYSTEM_DIR.resolve()), 'knowledge_base_path': str((config.SYSTEM_DIR / 'knowledge_base').resolve()), 'logs_path': str(config.LOGS_DIR.resolve())}
    elif normalized_key in ('daily_suggestions', 'suggestions', 'daily_suggestion'):
        return get_latest_daily_suggestions() or {}
    if normalized_key in db._PARSED_SCHEMA:
        table_name = normalized_key
        table_spec = db._PARSED_SCHEMA[table_name]
        types = table_spec.get('types', {})
        cursor = db._DB_CONN.execute(f'SELECT * FROM {table_name} LIMIT 1')
        row = cursor.fetchone()
        if not row:
            return {}
        col_names = [d[0] for d in cursor.description]
        result: Dict[str, Any] = {}
        for col_name, val in zip(col_names, row):
            if col_name.lower() == 'id':
                continue
            col_type = types.get(col_name.lower(), '')
            if not col_type:
                if col_name.upper().startswith(('IS_', 'AUTO_', 'SHOW_', 'STORE_')):
                    col_type = 'BOOLEAN'
                elif isinstance(val, int):
                    col_type = 'INTEGER'
            if 'BOOLEAN' in col_type.upper():
                result[col_name] = bool(val) if val is not None else False
            elif 'INT' in col_type.upper():
                result[col_name] = int(val) if val is not None else None
            elif 'REAL' in col_type.upper() or 'FLOAT' in col_type.upper():
                result[col_name] = float(val) if val is not None else None
            else:
                result[col_name] = val
        if table_name == 'operator':
            result['mic_auto_start'] = get_voice_config().get('mic_auto_start', False)
        return result
    for table_name, table_spec in db._PARSED_SCHEMA.items():
        if normalized_key in table_spec['columns']:
            actual_col_name = table_spec['columns'][normalized_key][0]
            col_type = table_spec['types'].get(normalized_key, 'TEXT')
            cursor = db._DB_CONN.execute(f'SELECT {actual_col_name} FROM {table_name} LIMIT 1')
            row = cursor.fetchone()
            val = row[0] if row else None
            if 'BOOLEAN' in col_type:
                val = bool(val) if val is not None else None
            elif 'INT' in col_type:
                val = int(val) if val is not None else None
            elif 'REAL' in col_type or 'FLOAT' in col_type:
                val = float(val) if val is not None else None
            return {actual_col_name: val}
    raise KeyError(f"Configuration key '{key}' not found in Vault.")

def update_configuration(table_name: str, updates: Dict[str, Any]) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    normalized_table = table_name.strip().lower().replace('-', '_')
    if normalized_table == 'redis':
        normalized_table = 'message_broker'
    elif normalized_table in ('user', 'users'):
        normalized_table = 'user_details'
    elif normalized_table in ('engine', 'engine_workers'):
        return update_engine_workers(updates)
    elif normalized_table in ('voice_models', 'voice_model'):
        provider = updates.get('provider')
        if provider:
            return update_voice_model(provider, **{k: v for k, v in updates.items() if k != 'provider'})
        raise ValueError("Provider name must be specified when updating voice model configuration.")
    elif normalized_table in ('voice', 'voice_config', 'voice_settings'):
        return update_voice_config(updates)
    elif normalized_table == 'operator':
        if 'mic_auto_start' in updates:
            mic_val = updates.pop('mic_auto_start')
            update_voice_config({'mic_auto_start': mic_val})
    elif normalized_table in ('gnews', 'gnews_config', 'gnews_configs', 'news', 'news_config'):
        return update_gnews_config(**updates)
    if normalized_table not in db._PARSED_SCHEMA:
        raise KeyError(f"Unknown configuration group '{table_name}'")
    existing_info = db._DB_CONN.execute(f'PRAGMA table_info({normalized_table})').fetchall()
    existing_cols = {row[1].lower(): row[1] for row in existing_info}
    for k, v in updates.items():
        k_lower = k.lower()
        if k_lower not in existing_cols:
            col_type = 'BOOLEAN DEFAULT 0' if isinstance(v, bool) or k.upper().startswith(('IS_', 'AUTO_')) else 'INTEGER DEFAULT 0' if isinstance(v, int) else 'REAL' if isinstance(v, float) else 'TEXT'
            try:
                logger.info(f"Dynamically adding column '{k}' to '{normalized_table}'")
                db._DB_CONN.execute(f'ALTER TABLE {normalized_table} ADD COLUMN {k} {col_type}')
                db._DB_CONN.commit()
                existing_cols[k_lower] = k
            except Exception as e:
                logger.warning(f'Failed to add column {k} to {normalized_table}: {e}')
    set_clauses: List[str] = []
    values: List[Any] = []
    for k, v in updates.items():
        set_clauses.append(f'{k} = ?')
        if isinstance(v, bool):
            values.append(1 if v else 0)
        else:
            values.append(v)
    cursor = db._DB_CONN.execute(f'SELECT id FROM {normalized_table} LIMIT 1')
    row = cursor.fetchone()
    if not row:
        db._DB_CONN.execute(f'INSERT INTO {normalized_table} DEFAULT VALUES')
        db._DB_CONN.commit()
        row_id = db._DB_CONN.execute(f'SELECT id FROM {normalized_table} LIMIT 1').fetchone()[0]
    else:
        row_id = row[0]
    if set_clauses:
        sql = f"UPDATE {normalized_table} SET {', '.join(set_clauses)} WHERE id = ?"
        db._DB_CONN.execute(sql, [*values, row_id])
        db._DB_CONN.commit()
        save_config_storage()
    return get_configuration(normalized_table)

