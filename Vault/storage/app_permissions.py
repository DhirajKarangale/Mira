from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Tuple

from . import db
from .db import init_config_storage, save_config_storage

logger = logging.getLogger("mira.vault.config_storage")


def get_all_app_permissions() -> List[Dict[str, Any]]:
    if db._DB_CONN is None:
        init_config_storage()
    cursor = db._DB_CONN.execute('SELECT app_name, app_id, allowed_to_capture FROM app_permissions ORDER BY app_name COLLATE NOCASE ASC')
    rows = cursor.fetchall()
    return [{'app_name': row[0], 'app_id': row[1], 'allowed_to_capture': bool(row[2])} for row in rows]

def refresh_app_permissions(discovered_apps: List[Dict[str, str]]) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    deduped_discovered: Dict[str, Tuple[str, str]] = {}
    for app in discovered_apps:
        app_id = (app.get('app_id') or '').strip()
        app_name = (app.get('app_name') or '').strip()
        if not app_id:
            continue
        if not app_name:
            app_name = app_id
        app_id_key = app_id.lower()
        if app_id_key not in deduped_discovered:
            deduped_discovered[app_id_key] = (app_name, app_id)
    cursor = db._DB_CONN.execute('SELECT app_id, app_name, allowed_to_capture FROM app_permissions')
    existing_rows = cursor.fetchall()
    existing_map: Dict[str, Tuple[str, bool]] = {row[0].strip().lower(): (row[1], bool(row[2])) for row in existing_rows if row[0]}
    added_count = 0
    preserved_count = 0
    removed_count = 0
    for existing_id_key in list(existing_map.keys()):
        if existing_id_key not in deduped_discovered:
            db._DB_CONN.execute('DELETE FROM app_permissions WHERE LOWER(app_id) = ?', (existing_id_key,))
            removed_count += 1
    for app_id_key, (app_name, original_app_id) in deduped_discovered.items():
        if app_id_key in existing_map:
            existing_name, _ = existing_map[app_id_key]
            if existing_name != app_name:
                db._DB_CONN.execute('UPDATE app_permissions SET app_name = ? WHERE LOWER(app_id) = ?', (app_name, app_id_key))
            preserved_count += 1
        else:
            db._DB_CONN.execute('INSERT INTO app_permissions (app_id, app_name, allowed_to_capture) VALUES (?, ?, 1)', (original_app_id, app_name))
            added_count += 1
    db._DB_CONN.commit()
    save_config_storage()
    total_count = db._DB_CONN.execute('SELECT count(*) FROM app_permissions').fetchone()[0]
    logger.info(f'Refreshed app permissions: {total_count} total, {added_count} added, {removed_count} removed, {preserved_count} preserved')
    return {'status': 'success', 'message': 'App list refreshed successfully', 'total': total_count, 'added': added_count, 'removed': removed_count, 'preserved': preserved_count}

def update_app_permission(app_id: str, allowed_to_capture: bool) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    clean_id = app_id.strip()
    if not clean_id:
        raise ValueError('app_id cannot be empty')
    cursor = db._DB_CONN.execute('SELECT app_name, app_id, allowed_to_capture FROM app_permissions WHERE LOWER(app_id) = LOWER(?)', (clean_id,))
    row = cursor.fetchone()
    if not row:
        raise KeyError(f"Application with app_id '{clean_id}' not found in Vault.")
    perm_val = 1 if allowed_to_capture else 0
    db._DB_CONN.execute('UPDATE app_permissions SET allowed_to_capture = ? WHERE LOWER(app_id) = LOWER(?)', (perm_val, clean_id))
    db._DB_CONN.commit()
    save_config_storage()
    updated = {'app_name': row[0], 'app_id': row[1], 'allowed_to_capture': bool(allowed_to_capture)}
    logger.info(f"Updated capture permission for '{updated['app_name']}' ({clean_id}) -> {allowed_to_capture}")
    return updated

