from __future__ import annotations

import logging

from .common import REPO_ROOT

logger = logging.getLogger("mira.engine.chat.mira_assistant.operations")


def handle_database_op(query: str) -> str:
    """
    Queries Vault encrypted database tables, chat session statistics,
    and Memory Qdrant knowledge base storage metrics.
    """
    import config_storage
    config_storage.init_config_storage()
    from config import CONFIG

    lines = ["### 🗄️ MIRA Database & Vector Storage Status", ""]

    # 1. Configured Credentials in Vault
    lines.append("#### 🔐 Configured Credentials in Vault:")
    ai_configs = config_storage.get_all_ai_configs()
    for item in ai_configs:
        prov = item.get("llm_provider", "Unknown").title()
        k_count = len(item.get("keys") or [])
        lines.append(f"- **{prov} AI Keys**: **{k_count}** configured (Active: #{item.get('current_key', 0) + 1})")

    gn = config_storage.get_gnews_config() or {}
    lines.append(f"- **GNews API Keys**: **{len(gn.get('keys') or [])}** configured")

    vk = config_storage.get_voice_keys("elevenlabs") or {}
    lines.append(f"- **ElevenLabs Voice Keys**: **{len(vk.get('keys') or [])}** configured")

    # 2. Vault SQLite Tables
    conn = config_storage._DB_CONN
    if conn:
        try:
            cur = conn.execute("SELECT count(*) FROM chat_sessions")
            sessions_count = cur.fetchone()[0]
        except Exception:
            sessions_count = 0

        try:
            cur = conn.execute("SELECT count(*) FROM chat_messages")
            messages_count = cur.fetchone()[0]
        except Exception:
            messages_count = 0

        try:
            cur = conn.execute("SELECT count(*) FROM daily_suggestions")
            suggestions_count = cur.fetchone()[0]
        except Exception:
            suggestions_count = 0

        try:
            cur = conn.execute("SELECT count(*) FROM app_permissions")
            apps_count = cur.fetchone()[0]
        except Exception:
            apps_count = 0

        enc_db_path = REPO_ROOT / "Vault" / "system" / "config.db.enc"
        db_size_kb = round(enc_db_path.stat().st_size / 1024, 2) if enc_db_path.exists() else 0.0

        lines.append("")
        lines.append("#### 📋 Vault Database Tables & Counts:")
        lines.append(f"- **Encrypted Vault Database**: `Vault/system/config.db.enc` ({db_size_kb} KB)")
        lines.append(f"- **Chat Sessions**: **{sessions_count}** sessions ({messages_count} total messages)")
        lines.append(f"- **Daily Suggestions Records**: **{suggestions_count}** entries")
        lines.append(f"- **Discovered Applications**: **{apps_count}** registered apps")
        for tbl in ("ai_configs", "gnews_config", "voice_models"):
            try:
                cur = conn.execute(f"SELECT count(*) FROM {tbl}")
                cnt = cur.fetchone()[0]
                lines.append(f"- **`{tbl}`**: **{cnt}** records")
            except Exception:
                pass

    # 3. Memory Qdrant Knowledge Bases
    kb_parent = REPO_ROOT / "Vault" / "system" / "knowledge_base"
    lines.append("")
    lines.append("#### 🧠 Vector Knowledge Bases (Memory & System):")

    if kb_parent.exists():
        sub_kbs = [p for p in kb_parent.iterdir() if p.is_dir() and (p / "collection" / "knowledge_base" / "storage.sqlite").exists()]
        if sub_kbs:
            for kb in sub_kbs:
                sqlite_f = kb / "collection" / "knowledge_base" / "storage.sqlite"
                size_mb = round(sqlite_f.stat().st_size / (1024 * 1024), 2)
                lines.append(f"- `knowledge_base/{kb.name}`: Qdrant on-disk collection ({size_mb} MB)")
        else:
            lines.append("- *No partitioned activity knowledge bases currently on disk.*")

    mira_kb_path = REPO_ROOT / "Vault" / "system" / "knowledge_base_mira"
    if mira_kb_path.exists():
        sq = mira_kb_path / "collection" / "knowledge_base" / "storage.sqlite"
        if sq.exists():
            lines.append(f"- `knowledge_base_mira`: Master System Knowledge Base ({round(sq.stat().st_size / (1024 * 1024), 2)} MB)")

    return "\n".join(lines)

