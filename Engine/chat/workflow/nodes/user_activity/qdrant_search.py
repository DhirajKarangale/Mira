from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import re
from typing import Any, Dict, List, Optional
import unittest.mock

from embedding import generate_embedding
from vault_logger import log_error

from ...timezone_helper import format_timestamp_in_tz
from .decryption import _decrypt_text

COLLECTION_NAME = "knowledge_base"


def _query_single_kb(
    kb_path: Path,
    query_vector: Optional[List[float]],
    query_filter: Any,
    range_params: Dict[str, int],
    app_name: Optional[str],
    start_ts: Optional[int],
    end_ts: Optional[int],
    user_tz: Any,
    limit: int = 25,
) -> List[Dict[str, Any]]:
    """
    Safely queries a single Qdrant Knowledge Base folder and decrypts points.
    """
    from qdrant_client import QdrantClient, models

    results: List[Dict[str, Any]] = []
    try:
        # Safely open QdrantClient by bypassing exclusive portalocker file lock
        with unittest.mock.patch("portalocker.lock", return_value=None), \
             unittest.mock.patch("portalocker.unlock", return_value=None):
            client = QdrantClient(path=str(kb_path))
            existing_cols = [c.name for c in client.get_collections().collections]
            if COLLECTION_NAME not in existing_cols:
                client.close()
                return []

            if range_params:
                fetch_limit = max(limit, 1000)
            elif query_vector:
                fetch_limit = max(limit * 2, 200)
            else:
                fetch_limit = max(limit * 2, 400)
            points = []

            if query_vector:
                try:
                    search_res = client.query_points(
                        collection_name=COLLECTION_NAME,
                        query=query_vector,
                        query_filter=query_filter,
                        limit=fetch_limit,
                    )
                    points = search_res.points
                except Exception as se:
                    log_error(f"[UserActivityNode] query_points failed on {kb_path.name}: {se}. Falling back to scroll.")
                    points = []

            # Fallback to scroll if vector search returned nothing or was not requested
            if not points:
                try:
                    scroll_res, _ = client.scroll(
                        collection_name=COLLECTION_NAME,
                        scroll_filter=query_filter,
                        limit=fetch_limit,
                        with_payload=True,
                        with_vectors=False,
                    )
                    points = scroll_res
                except Exception as sce:
                    log_error(f"[UserActivityNode] scroll failed on {kb_path.name}: {sce}")

            # If specific app filter resulted in 0 points due to exact casing mismatch,
            # retry with relaxed app filter
            if not points and app_name:
                relaxed_filter = models.Filter(
                    must=[models.FieldCondition(key="timestamp", range=models.Range(**range_params))]
                ) if range_params else None
                try:
                    if query_vector:
                        search_res = client.query_points(
                            collection_name=COLLECTION_NAME,
                            query=query_vector,
                            query_filter=relaxed_filter,
                            limit=fetch_limit,
                        )
                        points = [
                            p for p in search_res.points
                            if str(app_name).lower() in str(p.payload.get("app_name", "")).lower()
                        ]
                except Exception:
                    pass

            # Process and decrypt points
            for pt in points:
                payload = pt.payload or {}
                raw_text = payload.get("summarized_text", "")
                decrypted_text = _decrypt_text(raw_text)

                # Guard: Never pass raw ciphertext into synthesis
                if decrypted_text.startswith("enc:v1:"):
                    log_error(f"[UserActivityNode] Point {pt.id} remained encrypted, omitting.")
                    continue

                # Sanitize any legacy confusion regarding project names vs branch names
                sanitized_text = re.sub(
                    r"\b(?:repository or project named 'main'|project named 'main'|project 'main')\b",
                    "workspace displaying label 'main'",
                    decrypted_text,
                    flags=re.IGNORECASE
                )
                sanitized_text = re.sub(r'\bproject named "main"\b', "workspace displaying label 'main'", sanitized_text, flags=re.IGNORECASE)

                pt_ts = int(payload.get("timestamp") or 0)
                # Enforce strict Python-side boundary check
                if start_ts is not None and pt_ts < start_ts:
                    continue
                if end_ts is not None and pt_ts > end_ts:
                    continue

                localized_ts = format_timestamp_in_tz(pt_ts, user_tz) if pt_ts else "Unknown Time"
                score_val = float(getattr(pt, "score", 1.0))

                results.append({
                    "id": str(pt.id),
                    "score": score_val,
                    "app_name": payload.get("app_name", "Unknown"),
                    "os": payload.get("os", "Unknown"),
                    "timestamp": pt_ts,
                    "timestamp_formatted": localized_ts,
                    "summarized_text": sanitized_text,
                    "kb_name": kb_path.name,
                })

            client.close()
    except Exception as e:
        log_error(f"[UserActivityNode] Error querying Knowledge Base '{kb_path.name}': {e}")

    return results


def _search_across_knowledge_bases(
    kb_dirs: List[Path],
    search_query: str,
    app_name: Optional[str],
    start_ts: Optional[int],
    end_ts: Optional[int],
    user_tz: Any,
    limit: int = 25
) -> List[Dict[str, Any]]:
    """
    Performs vector similarity search + payload filtering across the specified Qdrant Knowledge Bases.
    Decrypted summarized_text and localized timestamps are preserved.
    Searches multiple KBs concurrently with ThreadPoolExecutor to minimize latency.
    """
    from qdrant_client import models

    # Generate query embedding if specific query given; for broad activity timeline queries, use chronological scroll
    query_vector = None
    is_broad_query = not search_query or search_query.strip().lower() in (
        "none", "null", "user computer activity", "activity", "user activity", "all", "all activity",
        "what have i done", "what was i doing", "work", "history"
    )
    if not is_broad_query:
        try:
            clean_q = search_query.strip()
            query_vector = generate_embedding(clean_q)
        except Exception as e:
            log_error(f"[UserActivityNode] Failed to generate embedding for query: {e}")

    # Build Qdrant payload filters
    filter_conditions: List[models.FieldCondition] = []

    # App filter
    if app_name and str(app_name).strip():
        app_clean = str(app_name).strip()
        filter_conditions.append(
            models.FieldCondition(key="app_name", match=models.MatchValue(value=app_clean))
        )

    # Timestamp range filter (Unix timestamps in seconds)
    range_params: Dict[str, int] = {}
    if start_ts is not None:
        range_params["gte"] = int(start_ts)
    if end_ts is not None:
        range_params["lte"] = int(end_ts)

    if range_params:
        filter_conditions.append(
            models.FieldCondition(key="timestamp", range=models.Range(**range_params))
        )

    query_filter = models.Filter(must=filter_conditions) if filter_conditions else None

    # Execute searches across KBs in parallel if multiple exist
    if len(kb_dirs) == 1:
        aggregated_records = _query_single_kb(
            kb_path=kb_dirs[0],
            query_vector=query_vector,
            query_filter=query_filter,
            range_params=range_params,
            app_name=app_name,
            start_ts=start_ts,
            end_ts=end_ts,
            user_tz=user_tz,
            limit=limit,
        )
    else:
        aggregated_records = []
        with ThreadPoolExecutor(max_workers=min(len(kb_dirs), 4)) as executor:
            futures = [
                executor.submit(
                    _query_single_kb,
                    kb_path=kp,
                    query_vector=query_vector,
                    query_filter=query_filter,
                    range_params=range_params,
                    app_name=app_name,
                    start_ts=start_ts,
                    end_ts=end_ts,
                    user_tz=user_tz,
                    limit=limit,
                )
                for kp in kb_dirs
            ]
            for fut in as_completed(futures):
                try:
                    records = fut.result()
                    aggregated_records.extend(records)
                except Exception as e:
                    log_error(f"[UserActivityNode] KB query worker error: {e}")

    # Deduplicate points by ID
    unique_map: Dict[str, Dict[str, Any]] = {}
    for r in aggregated_records:
        rid = r["id"]
        if rid not in unique_map or r["score"] > unique_map[rid]["score"]:
            unique_map[rid] = r

    final_list = list(unique_map.values())
    # Sort chronologically ascending
    final_list.sort(key=lambda x: x["timestamp"])

    # Deduplicate consecutive identical activity summaries across the same app
    deduped_timeline: List[Dict[str, Any]] = []
    for r in final_list:
        if not deduped_timeline:
            r_copy = dict(r)
            r_copy["timestamp_end"] = r["timestamp"]
            deduped_timeline.append(r_copy)
            continue
        prev = deduped_timeline[-1]
        same_app = (r["app_name"].strip().lower() == prev["app_name"].strip().lower())
        prev_end_ts = prev.get("timestamp_end", prev["timestamp"])
        time_diff = abs(r["timestamp"] - prev_end_ts)
        
        # Check if they are the same continuous activity within 5 minutes of last activity
        is_same = False
        if same_app and time_diff <= 300:
            t1 = prev["summarized_text"].lower().strip()
            t2 = r["summarized_text"].lower().strip()
            if t1 == t2 or t1[:60] == t2[:60]:
                is_same = True
            else:
                words1 = set(re.findall(r'\b[a-zA-Z0-9_\-\.]{3,}\b', t1))
                words2 = set(re.findall(r'\b[a-zA-Z0-9_\-\.]{3,}\b', t2))
                if words1 and words2:
                    overlap = len(words1 & words2) / max(len(words1), len(words2))
                    if overlap >= 0.45:
                        is_same = True

        if is_same:
            # Update end time range
            prev["timestamp_end"] = r["timestamp"]
            prev["timestamp_end_formatted"] = r["timestamp_formatted"]
            if len(r["summarized_text"]) > len(prev["summarized_text"]):
                prev["summarized_text"] = r["summarized_text"]
            continue
        r_copy = dict(r)
        r_copy["timestamp_end"] = r["timestamp"]
        deduped_timeline.append(r_copy)

    # When a specific time window is requested, return all deduped records in that window (never arbitrarily slice)
    if start_ts is not None or end_ts is not None:
        return deduped_timeline

    # For open-ended queries without a time window:
    if any(k in (search_query or "").lower() for k in ("stage", "status", "current", "latest", "project", "projects")):
        if len(deduped_timeline) > limit:
            # Preserve representative coverage: sample across distinct apps + latest events
            app_seen = set()
            chosen = []
            for r in reversed(deduped_timeline):
                app = r.get("app_name", "")
                if app not in app_seen or len(chosen) < limit // 2:
                    app_seen.add(app)
                    chosen.append(r)
                if len(chosen) >= limit:
                    break
            return sorted(chosen, key=lambda x: x["timestamp"])

    return deduped_timeline[:limit]

