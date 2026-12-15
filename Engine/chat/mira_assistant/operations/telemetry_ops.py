from __future__ import annotations

import logging

from . import common as _common  # ensures sys.path initialized

logger = logging.getLogger("mira.engine.chat.mira_assistant.operations")


def handle_streams_and_services_op(query: str) -> str:
    """
    Executes live inspections of Redis streams, consumer groups, pending entries (PEL),
    and validates service health across the MIRA ecosystem.
    """
    q_lower = query.strip().lower()
    is_only_services = any(w in q_lower for w in ("services status", "service status", "services online", "microservice", "microservices", "mira health", "health status", "is vault running", "is engine running", "is operator running", "is broker running")) and not any(w in q_lower for w in ("stream", "streams", "telemetry", "all"))
    is_only_streams = any(w in q_lower for w in ("redis stream", "redis streams", "stream status", "stream lengths", "consumer group", "pel status")) and not any(w in q_lower for w in ("health", "services", "telemetry", "all"))

    # Service health check section
    service_lines = [
        "### 🏥 Subsystem Microservice Health:",
        "| Microservice | Host / Port | Status | Protocol |",
        "| :--- | :---: | :---: | :---: |",
    ]
    import requests
    services_to_check = [
        ("Vault", "http://127.0.0.1:9001/health", "HTTP (PyNaCl/SQLite)"),
        ("Message Broker", "http://127.0.0.1:9002/health", "HTTP/REST (Redis)"),
        ("Operator", "http://127.0.0.1:9003/health", "HTTP (Rust Native)"),
        ("Engine", "http://127.0.0.1:9007/health", "HTTP / WebSocket (FastAPI)"),
    ]
    for name, url, proto in services_to_check:
        try:
            resp = requests.get(url, timeout=0.8)
            status_text = "🟢 Online (200 OK)" if resp.status_code == 200 else f"🟡 Status {resp.status_code}"
        except Exception:
            status_text = "🔴 Offline / Busy"
        port_str = url.split(":")[-1].split("/")[0]
        service_lines.append(f"| **{name}** | `127.0.0.1:{port_str}` | {status_text} | {proto} |")

    if is_only_services:
        return "\n".join(service_lines)

    # Redis streams check section
    stream_lines = ["### 📡 MIRA Live Telemetry & Redis Stream Status", ""]
    try:
        import redis
        r = redis.Redis(host="127.0.0.1", port=6379, protocol=2, socket_timeout=1.5)
        r.ping()
        redis_online = True
    except Exception as e:
        redis_online = False
        stream_lines.append(f"⚠️ **Redis Connection**: Offline or unreachable ({e}).")

    if redis_online:
        stream_keys = [
            ("mira:stream:operator_screen", "Raw Screen Frame Captures"),
            ("mira:stream:ocr_extraction", "OCR Text Extraction Pipeline"),
            ("mira:stream:ocr_summarization", "Activity Summarization Pipeline"),
            ("mira:stream:embedding_memory", "Dense Vector Ingestion Pipeline"),
            ("mira:stream:llm_chat", "Conversational Chat Workflows"),
            ("mira:stream:user_knowledge_base", "Knowledge Base Sync"),
        ]

        stream_lines.append("| Redis Stream | Description | Length | Consumer Groups | Pending (PEL) |")
        stream_lines.append("| :--- | :--- | :---: | :---: | :---: |")

        for key, desc in stream_keys:
            try:
                xlen = r.xlen(key) if r.exists(key) else 0
                groups = r.xinfo_groups(key) if r.exists(key) else []
                group_count = len(groups)
                total_pending = sum(g.get("pending", 0) for g in groups)
                stream_lines.append(f"| `{key.split(':')[-1]}` | {desc} | **{xlen}** | {group_count} | {total_pending} |")
            except Exception:
                stream_lines.append(f"| `{key.split(':')[-1]}` | {desc} | *idle* | 0 | 0 |")

    if is_only_streams:
        return "\n".join(stream_lines)

    # Combined full telemetry
    combined = stream_lines + [""] + service_lines
    return "\n".join(combined)

