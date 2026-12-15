from __future__ import annotations

import base64
from datetime import datetime, timezone
import json
import logging
import math
from typing import Any, Dict, List, Optional
import uuid

from . import db
from .db import init_config_storage, save_config_storage

logger = logging.getLogger("mira.vault.config_storage")


def _encode_cursor(data: Dict[str, Any]) -> str:
    raw = json.dumps(data)
    return base64.urlsafe_b64encode(raw.encode('utf-8')).decode('utf-8')

def _decode_cursor(cursor_str: Optional[str]) -> Optional[Dict[str, Any]]:
    if not cursor_str:
        return None
    try:
        raw = base64.urlsafe_b64decode(cursor_str.encode('utf-8')).decode('utf-8')
        return json.loads(raw)
    except Exception:
        return {"created_at": cursor_str}

def save_chat_message(
    session_id: str,
    role: str,
    content: str,
    chat_name: Optional[str] = None,
    message_id: Optional[str] = None,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()
    if role not in ('user', 'ai'):
        raise ValueError(f"Invalid role '{role}'. Role must be either 'user' or 'ai'.")
    if not session_id or not session_id.strip():
        session_id = str(uuid.uuid4())
    else:
        session_id = session_id.strip()

    msg_id = (message_id or str(uuid.uuid4())).strip()
    if not created_at:
        created_at = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')

    clean_chat_name = chat_name.strip() if chat_name and chat_name.strip() else None

    # If chat_name is provided, also backfill/update existing messages for this session
    if clean_chat_name:
        db._DB_CONN.execute(
            "UPDATE chats SET chat_name = ? WHERE session_id = ? AND (chat_name IS NULL OR chat_name = '')",
            (clean_chat_name, session_id)
        )
    else:
        # Inherit session's existing chat_name if previously named
        existing_name_row = db._DB_CONN.execute(
            "SELECT chat_name FROM chats WHERE session_id = ? AND chat_name IS NOT NULL AND trim(chat_name) != '' LIMIT 1",
            (session_id,)
        ).fetchone()
        if existing_name_row:
            clean_chat_name = existing_name_row[0]

    # Strict deduplication check: never store duplicate message in the same session
    existing_row = db._DB_CONN.execute(
        """
        SELECT id, session_id, chat_name, role, content, created_at
        FROM chats
        WHERE session_id = ? AND role = ? AND content = ?
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (session_id, role, content)
    ).fetchone()
    if existing_row:
        # Check if this exact message is already the latest message of this role in the session
        latest_role_row = db._DB_CONN.execute(
            """
            SELECT id, role, content FROM chats
            WHERE session_id = ? AND role = ?
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (session_id, role)
        ).fetchone()
        if latest_role_row and latest_role_row[2] == content:
            return {
                "id": existing_row[0],
                "session_id": existing_row[1],
                "chat_name": existing_row[2] or clean_chat_name,
                "role": existing_row[3],
                "content": existing_row[4],
                "created_at": existing_row[5],
            }
        # Also return existing if saved within 120 seconds
        existing_ts = existing_row[5]
        try:
            ex_dt = datetime.strptime(existing_ts, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
            now_dt = datetime.strptime(created_at, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
            if abs((now_dt - ex_dt).total_seconds()) <= 120:
                return {
                    "id": existing_row[0],
                    "session_id": existing_row[1],
                    "chat_name": existing_row[2] or clean_chat_name,
                    "role": existing_row[3],
                    "content": existing_row[4],
                    "created_at": existing_row[5],
                }
        except Exception:
            return {
                "id": existing_row[0],
                "session_id": existing_row[1],
                "chat_name": existing_row[2] or clean_chat_name,
                "role": existing_row[3],
                "content": existing_row[4],
                "created_at": existing_row[5],
            }

    db._DB_CONN.execute(
        """
        INSERT INTO chats (id, session_id, chat_name, role, content, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (msg_id, session_id, clean_chat_name, role, content, created_at)
    )
    db._DB_CONN.commit()
    save_config_storage()

    return {
        "id": msg_id,
        "session_id": session_id,
        "chat_name": clean_chat_name,
        "role": role,
        "content": content,
        "created_at": created_at,
    }

def get_chat_sessions(
    limit: int = 10,
    offset: int = 0,
    cursor: Optional[str] = None,
    page: Optional[int] = None,
) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()

    effective_limit = max(1, min(limit, 100))

    # Total distinct sessions
    total_row = db._DB_CONN.execute("SELECT count(DISTINCT session_id) FROM chats").fetchone()
    total_items = total_row[0] if total_row else 0
    total_pages = max(1, math.ceil(total_items / effective_limit))

    cursor_data = _decode_cursor(cursor)

    if cursor_data and "created_at" in cursor_data:
        cur_ts = cursor_data["created_at"]
        cur_sid = cursor_data.get("session_id", "")
        query = """
            WITH session_summaries AS (
                SELECT session_id,
                       COALESCE(MAX(CASE WHEN chat_name IS NOT NULL AND chat_name != '' THEN chat_name ELSE NULL END), session_id) as chat_name,
                       MAX(created_at) as latest_created_at,
                       count(*) as message_count
                FROM chats
                GROUP BY session_id
            )
            SELECT session_id, chat_name, latest_created_at, message_count
            FROM session_summaries
            WHERE (latest_created_at < ?) OR (latest_created_at = ? AND session_id < ?)
            ORDER BY latest_created_at DESC, session_id DESC
            LIMIT ?
        """
        cursor_exec = db._DB_CONN.execute(query, (cur_ts, cur_ts, cur_sid, effective_limit))
        rows = cursor_exec.fetchall()

        if page is not None and page >= 1:
            current_page = page
        else:
            preceding_query = """
                WITH session_summaries AS (
                    SELECT session_id, MAX(created_at) as latest_created_at
                    FROM chats
                    GROUP BY session_id
                )
                SELECT count(*)
                FROM session_summaries
                WHERE (latest_created_at > ?) OR (latest_created_at = ? AND session_id >= ?)
            """
            preceding_row = db._DB_CONN.execute(preceding_query, (cur_ts, cur_ts, cur_sid)).fetchone()
            preceding_count = preceding_row[0] if preceding_row else 0
            current_page = (preceding_count // effective_limit) + 1
    else:
        effective_page = page if page is not None and page >= 1 else 1
        calc_offset = offset if offset > 0 else (effective_page - 1) * effective_limit
        current_page = effective_page

        query = """
            WITH session_summaries AS (
                SELECT session_id,
                       COALESCE(MAX(CASE WHEN chat_name IS NOT NULL AND chat_name != '' THEN chat_name ELSE NULL END), session_id) as chat_name,
                       MAX(created_at) as latest_created_at,
                       count(*) as message_count
                FROM chats
                GROUP BY session_id
            )
            SELECT session_id, chat_name, latest_created_at, message_count
            FROM session_summaries
            ORDER BY latest_created_at DESC, session_id DESC
            LIMIT ? OFFSET ?
        """
        cursor_exec = db._DB_CONN.execute(query, (effective_limit, calc_offset))
        rows = cursor_exec.fetchall()

    sessions: List[Dict[str, Any]] = []
    for r in rows:
        sessions.append({
            "session_id": r[0],
            "chat_name": r[1] or r[0],
            "latest_created_at": r[2],
            "created_at": r[2],
            "message_count": r[3],
        })

    has_more = current_page < total_pages and len(sessions) > 0
    next_cursor = None
    if has_more and sessions:
        last = sessions[-1]
        next_cursor = _encode_cursor({
            "created_at": last["latest_created_at"],
            "session_id": last["session_id"],
        })

    return {
        "sessions": sessions,
        "total_pages": total_pages,
        "current_page": current_page,
        "total_items": total_items,
        "limit": effective_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }

def get_chats_by_session(
    session_id: str,
    limit: int = 30,
    offset: int = 0,
    cursor: Optional[str] = None,
    page: Optional[int] = None,
) -> Dict[str, Any]:
    if db._DB_CONN is None:
        init_config_storage()

    clean_sid = (session_id or "").strip()
    effective_limit = max(1, min(limit, 500))

    total_row = db._DB_CONN.execute("SELECT count(*) FROM chats WHERE session_id = ?", (clean_sid,)).fetchone()
    total_messages = total_row[0] if total_row else 0
    total_pages = max(1, math.ceil(total_messages / effective_limit))

    cursor_data = _decode_cursor(cursor)

    if cursor_data and "created_at" in cursor_data:
        cur_ts = cursor_data["created_at"]
        cur_id = cursor_data.get("id", "")
        query = """
            SELECT id, session_id, chat_name, role, content, created_at
            FROM chats
            WHERE session_id = ?
              AND ((created_at > ?) OR (created_at = ? AND id > ?))
            ORDER BY created_at ASC, id ASC
            LIMIT ?
        """
        cursor_exec = db._DB_CONN.execute(query, (clean_sid, cur_ts, cur_ts, cur_id, effective_limit))
        rows = cursor_exec.fetchall()

        if page is not None and page >= 1:
            current_page = page
        else:
            preceding_query = """
                SELECT count(*) FROM chats
                WHERE session_id = ?
                  AND ((created_at < ?) OR (created_at = ? AND id <= ?))
            """
            preceding_row = db._DB_CONN.execute(preceding_query, (clean_sid, cur_ts, cur_ts, cur_id)).fetchone()
            preceding_count = preceding_row[0] if preceding_row else 0
            current_page = (preceding_count // effective_limit) + 1
    else:
        effective_page = page if page is not None and page >= 1 else 1
        calc_offset = offset if offset > 0 else (effective_page - 1) * effective_limit
        current_page = effective_page

        query = """
            SELECT id, session_id, chat_name, role, content, created_at
            FROM chats
            WHERE session_id = ?
            ORDER BY created_at ASC, id ASC
            LIMIT ? OFFSET ?
        """
        cursor_exec = db._DB_CONN.execute(query, (clean_sid, effective_limit, calc_offset))
        rows = cursor_exec.fetchall()

    messages: List[Dict[str, Any]] = []
    for r in rows:
        messages.append({
            "id": r[0],
            "session_id": r[1],
            "chat_name": r[2],
            "role": r[3],
            "content": r[4],
            "created_at": r[5],
        })

    has_more = current_page < total_pages and len(messages) > 0
    next_cursor = None
    if has_more and messages:
        last = messages[-1]
        next_cursor = _encode_cursor({
            "created_at": last["created_at"],
            "id": last["id"],
        })

    session_name_row = db._DB_CONN.execute(
        "SELECT chat_name FROM chats WHERE session_id = ? AND chat_name IS NOT NULL AND trim(chat_name) != '' LIMIT 1",
        (clean_sid,)
    ).fetchone()
    current_chat_name = session_name_row[0] if session_name_row else None

    return {
        "session_id": clean_sid,
        "chat_name": current_chat_name,
        "messages": messages,
        "total_pages": total_pages,
        "current_page": current_page,
        "total_messages": total_messages,
        "limit": effective_limit,
        "next_cursor": next_cursor,
        "has_more": has_more,
    }

def update_chat_session_name(session_id: str, chat_name: str) -> bool:
    if db._DB_CONN is None:
        init_config_storage()
    clean_sid = (session_id or "").strip()
    clean_name = (chat_name or "").strip()
    if not clean_sid:
        return False
    cursor = db._DB_CONN.execute(
        "UPDATE chats SET chat_name = ? WHERE session_id = ?",
        (clean_name, clean_sid)
    )
    db._DB_CONN.commit()
    save_config_storage()
    return cursor.rowcount > 0

def get_chat_session_name(session_id: str) -> Optional[str]:
    if db._DB_CONN is None:
        init_config_storage()
    clean_sid = (session_id or "").strip()
    row = db._DB_CONN.execute(
        "SELECT chat_name FROM chats WHERE session_id = ? AND chat_name IS NOT NULL AND trim(chat_name) != '' LIMIT 1",
        (clean_sid,)
    ).fetchone()
    return row[0] if row else None

def delete_chat_session(session_id: str) -> bool:
    if db._DB_CONN is None:
        init_config_storage()
    clean_sid = (session_id or "").strip()
    db._DB_CONN.execute("DELETE FROM chats WHERE session_id = ?", (clean_sid,))
    db._DB_CONN.commit()
    save_config_storage()
    return True

def delete_all_chats() -> int:
    if db._DB_CONN is None:
        init_config_storage()
    cursor = db._DB_CONN.execute("DELETE FROM chats")
    deleted_count = cursor.rowcount
    db._DB_CONN.commit()
    save_config_storage()
    return deleted_count


# ==============================================================================
# Daily Suggestions Storage
# ==============================================================================

