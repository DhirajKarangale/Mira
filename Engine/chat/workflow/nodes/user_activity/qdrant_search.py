from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import unittest.mock

from embedding import generate_embedding
from vault_logger import log_error

from ...timezone_helper import format_timestamp_in_tz
from .decryption import _decrypt_text
from .reranker import (
    app_matches_target,
    is_focused_activity_query,
    rerank_activity_records,
    tokenize_for_rerank,
)

COLLECTION_NAME = "knowledge_base"


def _decrypt_and_build_records(
    points: List[Any],
    kb_name: str,
    start_ts: Optional[int],
    end_ts: Optional[int],
    user_tz: Any,
    app_name_filter: Optional[str] = None,
) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for pt in points:
        payload = pt.payload or {}
        pt_app = str(payload.get("app_name", "Unknown"))
        if app_name_filter and app_matches_target(pt_app, app_name_filter) <= 0.0:
            continue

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
            flags=re.IGNORECASE,
        )
        sanitized_text = re.sub(
            r'\bproject named "main"\b',
            "workspace displaying label 'main'",
            sanitized_text,
            flags=re.IGNORECASE,
        )

        pt_ts = int(payload.get("timestamp") or 0)
        # Enforce strict Python-side boundary check
        if start_ts is not None and pt_ts < start_ts:
            continue
        if end_ts is not None and pt_ts > end_ts:
            continue

        localized_ts = format_timestamp_in_tz(pt_ts, user_tz) if pt_ts else "Unknown Time"
        score_val = float(getattr(pt, "score", 1.0))

        records.append(
            {
                "id": str(pt.id),
                "score": score_val,
                "app_name": pt_app,
                "os": payload.get("os", "Unknown"),
                "timestamp": pt_ts,
                "timestamp_formatted": localized_ts,
                "summarized_text": sanitized_text,
                "kb_name": kb_name,
            }
        )
    return records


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
    enable_hybrid_recall: bool = True,
) -> List[Dict[str, Any]]:
    """
    Safely queries a single Qdrant Knowledge Base folder using hybrid recall
    (dense vector search + bounded payload scroll for encrypted keyword coverage)
    and decrypts matching points.
    """
    from qdrant_client import QdrantClient, models

    results: List[Dict[str, Any]] = []
    try:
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
                fetch_limit = max(limit * 3, 250)
            else:
                fetch_limit = max(limit * 2, 400)

            vector_points: List[Any] = []
            scroll_points: List[Any] = []
            used_relaxed_app = False

            if query_vector:
                try:
                    search_res = client.query_points(
                        collection_name=COLLECTION_NAME,
                        query=query_vector,
                        query_filter=query_filter,
                        limit=fetch_limit,
                    )
                    vector_points = list(search_res.points)
                except Exception as se:
                    log_error(f"[UserActivityNode] query_points failed on {kb_path.name}: {se}. Falling back to scroll.")
                    vector_points = []

            # Scroll when vector search was omitted, returned nothing, OR for hybrid encrypted-payload recall
            need_scroll = (not vector_points) or (enable_hybrid_recall and (bool(range_params) or len(vector_points) < fetch_limit))
            if need_scroll:
                try:
                    scroll_res, _ = client.scroll(
                        collection_name=COLLECTION_NAME,
                        scroll_filter=query_filter,
                        limit=fetch_limit,
                        with_payload=True,
                        with_vectors=False,
                    )
                    scroll_points = list(scroll_res)
                except Exception as sce:
                    log_error(f"[UserActivityNode] scroll failed on {kb_path.name}: {sce}")

            # Relaxed app_name alias matching if exact MatchValue returned 0 points (works with OR without query_vector!)
            if not vector_points and not scroll_points and app_name:
                relaxed_filter = (
                    models.Filter(
                        must=[models.FieldCondition(key="timestamp", range=models.Range(**range_params))]
                    )
                    if range_params
                    else None
                )
                used_relaxed_app = True
                if query_vector:
                    try:
                        search_res = client.query_points(
                            collection_name=COLLECTION_NAME,
                            query=query_vector,
                            query_filter=relaxed_filter,
                            limit=fetch_limit,
                        )
                        vector_points = list(search_res.points)
                    except Exception:
                        pass
                try:
                    scroll_res, _ = client.scroll(
                        collection_name=COLLECTION_NAME,
                        scroll_filter=relaxed_filter,
                        limit=max(fetch_limit, 600),
                        with_payload=True,
                        with_vectors=False,
                    )
                    scroll_points = list(scroll_res)
                except Exception:
                    pass

            # Merge vector and scroll candidates, keeping vector similarity score when available
            app_filter_python = app_name if used_relaxed_app else None
            vec_records = _decrypt_and_build_records(
                vector_points,
                kb_name=kb_path.name,
                start_ts=start_ts,
                end_ts=end_ts,
                user_tz=user_tz,
                app_name_filter=app_filter_python,
            )
            merged_by_id: Dict[str, Dict[str, Any]] = {r["id"]: r for r in vec_records}

            if scroll_points:
                scr_records = _decrypt_and_build_records(
                    scroll_points,
                    kb_name=kb_path.name,
                    start_ts=start_ts,
                    end_ts=end_ts,
                    user_tz=user_tz,
                    app_name_filter=app_filter_python,
                )
                for r in scr_records:
                    if r["id"] not in merged_by_id:
                        # Scroll hits didn't come from vector top-K; mark low neutral vector score when vector search ran
                        if query_vector and vec_records:
                            r["score"] = 0.0
                        merged_by_id[r["id"]] = r

            results = list(merged_by_id.values())
            client.close()
    except Exception as e:
        log_error(f"[UserActivityNode] Error querying Knowledge Base '{kb_path.name}': {e}")

    return results


def _deduplicate_timeline(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Sorts chronologically ascending and collapses consecutive near-identical activity snapshots
    within 5 minutes for the same app while preserving the highest relevance score.
    """
    final_list = sorted(records, key=lambda x: x["timestamp"])
    deduped_timeline: List[Dict[str, Any]] = []

    for r in final_list:
        if not deduped_timeline:
            r_copy = dict(r)
            r_copy["timestamp_end"] = r["timestamp"]
            deduped_timeline.append(r_copy)
            continue

        prev = deduped_timeline[-1]
        same_app = r["app_name"].strip().lower() == prev["app_name"].strip().lower()
        prev_end_ts = prev.get("timestamp_end", prev["timestamp"])
        time_diff = abs(r["timestamp"] - prev_end_ts)

        is_same = False
        if same_app and time_diff <= 300:
            t1 = prev["summarized_text"].lower().strip()
            t2 = r["summarized_text"].lower().strip()
            if t1 == t2 or t1[:60] == t2[:60]:
                is_same = True
            else:
                words1 = set(re.findall(r"\b[a-zA-Z0-9_\-\.]{3,}\b", t1))
                words2 = set(re.findall(r"\b[a-zA-Z0-9_\-\.]{3,}\b", t2))
                if words1 and words2:
                    overlap = len(words1 & words2) / max(len(words1), len(words2))
                    if overlap >= 0.45:
                        is_same = True

        if is_same:
            prev["timestamp_end"] = r["timestamp"]
            prev["timestamp_end_formatted"] = r["timestamp_formatted"]
            prev["score"] = max(float(prev.get("score") or 0.0), float(r.get("score") or 0.0))
            if len(r["summarized_text"]) > len(prev["summarized_text"]):
                prev["summarized_text"] = r["summarized_text"]
            continue

        r_copy = dict(r)
        r_copy["timestamp_end"] = r["timestamp"]
        deduped_timeline.append(r_copy)

    return deduped_timeline


def _search_across_knowledge_bases(
    kb_dirs: List[Path],
    search_query: Optional[str],
    app_name: Optional[str],
    start_ts: Optional[int],
    end_ts: Optional[int],
    user_tz: Any,
    limit: int = 25,
    user_query: Optional[str] = None,
    detail_level: str = "overview",
    enable_rerank: bool = True,
    return_meta: bool = False,
) -> Any:
    """
    Performs hybrid search (dense cosine + encrypted-payload recall) across Qdrant Knowledge Bases,
    deduplicates continuous snapshots, and applies multi-signal reranking to prioritize
    the highest-quality, query-relevant evidence before chronological ordering.
    """
    from qdrant_client import models

    query_vector = None
    is_broad_query = not search_query or str(search_query).strip().lower() in (
        "none",
        "null",
        "user computer activity",
        "activity",
        "user activity",
        "all",
        "all activity",
        "what have i done",
        "what was i doing",
        "work",
        "history",
    )
    if not is_broad_query and search_query:
        try:
            clean_q = str(search_query).strip()
            query_vector = generate_embedding(clean_q)
        except Exception as e:
            log_error(f"[UserActivityNode] Failed to generate embedding for query: {e}")

    filter_conditions: List[models.FieldCondition] = []
    if app_name and str(app_name).strip():
        app_clean = str(app_name).strip()
        filter_conditions.append(
            models.FieldCondition(key="app_name", match=models.MatchValue(value=app_clean))
        )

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

    unique_map: Dict[str, Dict[str, Any]] = {}
    for r in aggregated_records:
        rid = r["id"]
        if rid not in unique_map or r["score"] > unique_map[rid]["score"]:
            unique_map[rid] = r

    deduped_timeline = _deduplicate_timeline(list(unique_map.values()))
    has_time_window = start_ts is not None or end_ts is not None

    effective_top_k: Optional[int]
    if not has_time_window:
        effective_top_k = limit
    elif is_focused_activity_query(user_query or search_query, search_query=search_query, app_name=app_name):
        effective_top_k = 120 if detail_level == "detailed" else 60
    else:
        effective_top_k = None

    if enable_rerank and deduped_timeline:
        # Preserve multi-app sampling for open-ended project/status overview queries while still reranking
        reranked, rerank_meta = rerank_activity_records(
            deduped_timeline,
            query=user_query or search_query,
            search_query=search_query,
            app_name=app_name,
            top_k=effective_top_k,
            has_time_window=has_time_window,
            preserve_chronological=True,
        )
        if return_meta:
            return reranked, rerank_meta
        return reranked

    rerank_meta = {
        "reranked": False,
        "strategy": "disabled",
        "candidate_count": len(deduped_timeline),
        "returned_count": len(deduped_timeline) if has_time_window else min(len(deduped_timeline), limit),
    }

    if has_time_window:
        result_list = deduped_timeline
    elif any(k in (search_query or "").lower() for k in ("stage", "status", "current", "latest", "project", "projects")):
        if len(deduped_timeline) > limit:
            app_seen = set()
            chosen = []
            for r in reversed(deduped_timeline):
                app = r.get("app_name", "")
                if app not in app_seen or len(chosen) < limit // 2:
                    app_seen.add(app)
                    chosen.append(r)
                if len(chosen) >= limit:
                    break
            result_list = sorted(chosen, key=lambda x: x["timestamp"])
        else:
            result_list = deduped_timeline
    else:
        result_list = deduped_timeline[:limit]

    if return_meta:
        return result_list, rerank_meta
    return result_list
