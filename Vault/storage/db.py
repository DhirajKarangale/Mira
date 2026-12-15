from __future__ import annotations

import logging
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, Optional, Tuple

try:
    from .. import config
    from ..crypto import decrypt_log_data, encrypt_log_data
except ImportError:
    import config
    from crypto import decrypt_log_data, encrypt_log_data

logger = logging.getLogger("mira.vault.config_storage")

_DB_CONN: Optional[sqlite3.Connection] = None
_PARSED_SCHEMA: Dict[str, Dict[str, Any]] = {}
_ACTIVE_ENC_DB_PATH: Optional[Path] = None
TABLE_REGEX = re.compile('CREATE\\s+TABLE\\s+(?:IF\\s+NOT\\s+EXISTS\\s+)?([a-zA-Z0-9_]+)\\s*\\((.*?)\\);', re.DOTALL | re.IGNORECASE)
INDEX_REGEX = re.compile(r'CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?.*?;', re.DOTALL | re.IGNORECASE)

def get_schema_file_path() -> Path:
    return getattr(config, 'SCHEMA_FILE_PATH', config.VAULT_DIR / 'schema.sql')

def get_encrypted_db_path() -> Path:
    return config.SYSTEM_DIR / 'config.db.enc'

def parse_schema_file(schema_path: Optional[Path]=None) -> Dict[str, Dict[str, Any]]:
    if schema_path is None:
        schema_path = get_schema_file_path()
    if not schema_path.exists():
        raise FileNotFoundError(f'Schema file not found at: {schema_path}')
    content = schema_path.read_text(encoding='utf-8')
    tables: Dict[str, Dict[str, Any]] = {}
    for match in TABLE_REGEX.finditer(content):
        table_name = match.group(1).lower()
        body = match.group(2)
        columns: Dict[str, Tuple[str, str]] = {}
        types: Dict[str, str] = {}
        for line in body.strip().splitlines():
            line = line.strip().rstrip(',')
            if not line or line.startswith('--'):
                continue
            parts = line.split()
            col_name = parts[0]
            col_type = parts[1].upper() if len(parts) > 1 else 'TEXT'
            columns[col_name.lower()] = (col_name, line)
            types[col_name.lower()] = col_type
        tables[table_name] = {'table_name': table_name, 'raw_name': match.group(1), 'columns': columns, 'types': types, 'body': body, 'create_sql': f'CREATE TABLE IF NOT EXISTS {table_name} ({body});'}
    return tables

def init_config_storage(schema_path: Optional[Path]=None, enc_db_path: Optional[Path]=None) -> None:
    global _DB_CONN, _PARSED_SCHEMA, _ACTIVE_ENC_DB_PATH
    config.SYSTEM_DIR.mkdir(parents=True, exist_ok=True)
    if enc_db_path is None:
        enc_db_path = get_encrypted_db_path()
    _ACTIVE_ENC_DB_PATH = enc_db_path
    _PARSED_SCHEMA = parse_schema_file(schema_path)
    _DB_CONN = sqlite3.connect(':memory:', check_same_thread=False)
    if enc_db_path.exists():
        try:
            encrypted_bytes = enc_db_path.read_bytes()
            if encrypted_bytes:
                decrypted_bytes = decrypt_log_data(encrypted_bytes)
                _DB_CONN.deserialize(decrypted_bytes)
                logger.info(f'Loaded and decrypted configuration database from {enc_db_path}')
        except Exception as e:
            logger.error(f'Failed to decrypt existing config database ({e}), starting clean.')
    for table_name, table_spec in _PARSED_SCHEMA.items():
        exists = _DB_CONN.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name=?", (table_name,)).fetchone()[0]
        if not exists:
            logger.info(f"Creating missing configuration table: '{table_name}'")
            _DB_CONN.execute(table_spec['create_sql'])
            if table_name not in ('app_permissions', 'ai_configs', 'chats', 'gnews_config', 'voice_models'):
                _DB_CONN.execute(f'INSERT INTO {table_name} DEFAULT VALUES')
            _DB_CONN.commit()
        else:
            existing_info = _DB_CONN.execute(f'PRAGMA table_info({table_name})').fetchall()
            existing_cols = {row[1].lower(): row[1] for row in existing_info}
            target_cols = table_spec['columns']
            for col_key, (col_name, col_def) in target_cols.items():
                if col_key not in existing_cols:
                    logger.info(f"Adding missing column '{col_name}' to table '{table_name}'")
                    _DB_CONN.execute(f'ALTER TABLE {table_name} ADD COLUMN {col_def}')
                    _DB_CONN.commit()
            if table_name == 'daily_suggestions':
                if 'whether' in existing_cols and 'weather' in target_cols:
                    try:
                        _DB_CONN.execute("UPDATE daily_suggestions SET weather = whether WHERE (weather IS NULL OR weather = '{}') AND whether IS NOT NULL")
                        _DB_CONN.commit()
                    except Exception:
                        pass
                if 'date_whether' in existing_cols and 'date_weather' in target_cols:
                    try:
                        _DB_CONN.execute("UPDATE daily_suggestions SET date_weather = date_whether WHERE date_weather IS NULL AND date_whether IS NOT NULL")
                        _DB_CONN.commit()
                    except Exception:
                        pass
            if table_name == 'operator' and 'mic_auto_start' in existing_cols:
                try:
                    op_row = _DB_CONN.execute("SELECT mic_auto_start FROM operator LIMIT 1").fetchone()
                    if op_row and op_row[0] is not None:
                        vc_exists = _DB_CONN.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='voice_config'").fetchone()[0]
                        if vc_exists:
                            _DB_CONN.execute("UPDATE voice_config SET mic_auto_start = ? WHERE id = (SELECT id FROM voice_config LIMIT 1)", (op_row[0],))
                            _DB_CONN.commit()
                except Exception as ex_mig:
                    logger.debug(f"Migrating mic_auto_start error: {ex_mig}")
            for col_key, col_name in existing_cols.items():
                if col_key not in target_cols and col_key != 'id':
                    logger.info(f"Dropping obsolete column '{col_name}' from table '{table_name}'")
                    try:
                        _DB_CONN.execute(f'ALTER TABLE {table_name} DROP COLUMN {col_name}')
                        _DB_CONN.commit()
                    except Exception as e:
                        logger.error(f"Failed to drop column '{col_name}' from '{table_name}': {e}")
            if table_name not in ('app_permissions', 'ai_configs', 'chats', 'gnews_config', 'voice_models'):
                count = _DB_CONN.execute(f'SELECT count(*) FROM {table_name}').fetchone()[0]
                if count == 0:
                    _DB_CONN.execute(f'INSERT INTO {table_name} DEFAULT VALUES')
                    _DB_CONN.commit()
                elif table_name == 'logs':
                    _DB_CONN.execute('UPDATE logs SET show_logs_vault = 1 WHERE show_logs_vault IS NULL')
                    _DB_CONN.execute('UPDATE logs SET store_logs_vault = 1 WHERE store_logs_vault IS NULL')
                    _DB_CONN.commit()
                elif table_name == 'engine_workers':
                    if 'llm_workers' in existing_cols and 'chat_workers' in target_cols:
                        try:
                            _DB_CONN.execute('UPDATE engine_workers SET chat_workers = llm_workers WHERE chat_workers IS NULL')
                            _DB_CONN.commit()
                        except Exception:
                            pass
                    _DB_CONN.execute('UPDATE engine_workers SET chat_workers = 1 WHERE chat_workers IS NULL')
                    _DB_CONN.execute('UPDATE engine_workers SET chat_workers_poll_time = 1.0 WHERE chat_workers_poll_time IS NULL')
                    _DB_CONN.execute('UPDATE engine_workers SET embedding_vector_store_workers = 1 WHERE embedding_vector_store_workers IS NULL')
                    _DB_CONN.execute('UPDATE engine_workers SET embedding_vector_store_workers_poll_time = 1.0 WHERE embedding_vector_store_workers_poll_time IS NULL')
                    _DB_CONN.commit()
                elif table_name == 'operator':
                    _DB_CONN.execute("UPDATE operator SET KNOWLEDGE_BASE_RETENTION_PERIOD = 'Never auto delete' WHERE KNOWLEDGE_BASE_RETENTION_PERIOD IS NULL")
                    _DB_CONN.execute("UPDATE operator SET AUTO_START = 1 WHERE AUTO_START IS NULL")
                    _DB_CONN.commit()
            elif table_name == 'app_permissions':
                _DB_CONN.execute("DELETE FROM app_permissions WHERE app_id IS NULL OR app_id = ''")
                _DB_CONN.commit()
    from .ai_configs import _seed_default_ai_configs
    from .ai_configs import _seed_default_ai_configs
    _seed_default_ai_configs()
    from .gnews import _seed_default_gnews_config
    from .gnews import _seed_default_gnews_config
    _seed_default_gnews_config()
    from .voice_configs import _seed_default_voice_models
    from .voice_configs import _seed_default_voice_models
    _seed_default_voice_models()
    try:
        schema_file = schema_path if schema_path is not None else get_schema_file_path()
        if schema_file.exists():
            schema_content = schema_file.read_text(encoding='utf-8')
            for match in INDEX_REGEX.finditer(schema_content):
                idx_sql = match.group(0).strip()
                if idx_sql:
                    try:
                        _DB_CONN.execute(idx_sql)
                    except Exception as ex_idx:
                        logger.debug(f"Index execution error for '{idx_sql}': {ex_idx}")
            _DB_CONN.commit()
    except Exception as e:
        logger.debug(f"Automatic schema index creation: {e}")

    try:
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_chats_session_id ON chats(session_id)")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_chats_session_created ON chats(session_id, created_at)")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_chats_created ON chats(created_at)")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_chats_session_created_id ON chats(session_id, created_at ASC, id ASC)")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_chats_session_role_created ON chats(session_id, role, created_at DESC, id DESC)")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_app_permissions_name ON app_permissions(app_name COLLATE NOCASE ASC)")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_app_permissions_lower_app_id ON app_permissions(LOWER(app_id))")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_voice_models_provider ON voice_models(provider)")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_voice_models_lower_provider ON voice_models(LOWER(provider))")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_voice_models_total_keys ON voice_models(total_keys)")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_voice_config_master ON voice_config(voice_enable_master)")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_voice_config_while_typing ON voice_config(voice_enable_while_typing)")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_voice_config_mic_auto ON voice_config(mic_auto_start)")
        _DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_daily_suggestions_date ON daily_suggestions(date_suggestions DESC)")
        _DB_CONN.commit()
    except Exception as e:
        logger.debug(f"Index creation fallback: {e}")
    try:
        cleanup_duplicate_chats()
    except Exception as e:
        logger.debug(f"Cleanup duplicate chats: {e}")
    from .env_sync import sync_env_keys
    from .env_sync import sync_env_keys
    sync_env_keys(force=True)
    save_config_storage(enc_db_path)

def cleanup_duplicate_chats() -> int:
    global _DB_CONN
    if _DB_CONN is None:
        return 0
    try:
        cursor = _DB_CONN.execute("""
            DELETE FROM chats
            WHERE id IN (
                SELECT c2.id
                FROM chats c1
                JOIN chats c2
                  ON c1.session_id = c2.session_id
                 AND c1.role = c2.role
                 AND c1.content = c2.content
                 AND c1.rowid < c2.rowid
            )
        """)
        deleted = cursor.rowcount
        if deleted > 0:
            _DB_CONN.commit()
            save_config_storage()
            logger.info(f"Cleaned up {deleted} duplicate chat records in Vault")
        return deleted
    except Exception as e:
        logger.error(f"Error cleaning duplicate chats: {e}")
        return 0

def save_config_storage(enc_db_path: Optional[Path]=None) -> None:
    global _DB_CONN
    if _DB_CONN is None:
        return
    if enc_db_path is None:
        enc_db_path = _ACTIVE_ENC_DB_PATH or get_encrypted_db_path()
    raw_bytes = _DB_CONN.serialize()
    encrypted_bytes = encrypt_log_data(raw_bytes)
    temp_path = enc_db_path.with_suffix('.tmp')
    temp_path.write_bytes(encrypted_bytes)
    temp_path.replace(enc_db_path)
    logger.debug(f'Saved and encrypted configuration storage to {enc_db_path}')



def get_db_conn() -> Optional[sqlite3.Connection]:
    return _DB_CONN


def get_parsed_schema() -> Dict[str, Dict[str, Any]]:
    return _PARSED_SCHEMA
