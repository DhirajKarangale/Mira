from __future__ import annotations

from datetime import datetime
from typing import Any, Dict

from vault_logger import log

from ...shared import inherit_time_expression_from_history
from ...state import AgentState
from ...timezone_helper import parse_time_expression, resolve_user_timezone
from .formatter import _formulate_activity_response
from .kb_discovery import _find_relevant_knowledge_bases
from .qdrant_search import _search_across_knowledge_bases
from .query_parser import _understand_activity_query, extract_activity_params_fast


def user_activity_node(state: AgentState) -> Dict[str, Any]:
    """
    Step 4: User Activity Node.
    Retrieves information from the user's Knowledge Bases stored in Qdrant.
    - Understands the query requirements (search terms, app filter, time expressions).
    - Parses relative/absolute time expressions and converts to UTC Unix timestamps.
    - Resolves user timezone from their profile.
    - Searches across relevant Knowledge Bases (including historical ones).
    - Uses vector search on 'summarized_text' and payload filters for 'app_name' and 'timestamp'.
    - Preserves timestamps, application names, and content for answer generation.
    - Accurately reports when no data is found so synthesis never invents.
    """
    user_query = state.get("user_query", "").strip()
    chat_history = state.get("chat_history", [])
    user_profile = state.get("user_profile", {})
    user_tz = resolve_user_timezone(user_profile)
    now_in_tz = datetime.now(user_tz)

    log(f"[UserActivityNode] Processing activity retrieval for user '{user_profile.get('user_name', 'User')}' (tz={user_tz})")

    # Step 4A: Check if retrieval plan was pre-computed by decision_node (eliminates redundant LLM round-trip)
    plan = state.get("retrieval_plan") or state.get("tool_parameters") or {}
    detail_level = state.get("detail_level") or plan.get("detail_level") or "overview"
    if ("time_expression" in plan) or plan.get("app_name") or (plan.get("search_query") is not None):
        search_query = plan.get("search_query")
        app_filter = plan.get("app_name")
        raw_time_expr = plan.get("time_expression")
        # If decision fast-path left search_query and app_name empty, enrich deterministically at 0ms
        if search_query is None and not app_filter:
            fast_extracted = extract_activity_params_fast(state.get("resolved_query") or user_query)
            search_query = fast_extracted.get("search_query")
            app_filter = fast_extracted.get("app_name")
        log(f"[UserActivityNode] Using pre-planned retrieval parameters (detail={detail_level}): app={app_filter}, time='{raw_time_expr}', query='{search_query}'")
    else:
        # Fallback to fast extraction + query understanding LLM call if invoked directly without decision node planning
        query_params = _understand_activity_query(user_query, chat_history, now_in_tz, user_tz)
        search_query = query_params.get("search_query")
        app_filter = query_params.get("app_name")
        raw_time_expr = query_params.get("time_expression") or user_query
        if search_query is None and not app_filter:
            fast_extracted = extract_activity_params_fast(user_query)
            search_query = fast_extracted.get("search_query")
            app_filter = fast_extracted.get("app_name")

    # If raw_time_expr is missing or empty on a follow-up, inherit from recent user turn in history
    if (not raw_time_expr or str(raw_time_expr).lower() in ("none", "null", "")) and chat_history:
        inherited_date = inherit_time_expression_from_history(chat_history, user_query, now_in_tz)
        if inherited_date:
            raw_time_expr = inherited_date
            log(f"[UserActivityNode] Fallback inherited date '{raw_time_expr}' from previous user turn")

    # Step 4B: Parse time boundaries into UTC Unix timestamps
    start_ts, end_ts, time_desc = parse_time_expression(raw_time_expr, user_tz, now_in_tz)
    log(f"[UserActivityNode] Time window: '{time_desc}' (start_ts={start_ts}, end_ts={end_ts}), app_filter='{app_filter}', query='{search_query}'")

    # Step 4C: Identify relevant Knowledge Bases (current & historical)
    kb_dirs = _find_relevant_knowledge_bases(start_ts, end_ts, user_tz)
    log(f"[UserActivityNode] Found {len(kb_dirs)} relevant Knowledge Base folder(s) to search: {[d.name for d in kb_dirs]}")

    if not kb_dirs:
        log("[UserActivityNode] No Knowledge Base directories found on system.")
        retrieved_context = {
            "found": False,
            "count": 0,
            "records": [],
            "time_description": time_desc,
            "search_query": search_query,
            "app_filter": app_filter,
            "kbs_searched": [],
            "message": "No Knowledge Base stores found on the system for this period.",
        }
        activity_answer = f"No activity records were found for {time_desc}."
        current_outputs = dict(state.get("node_outputs") or {})
        current_outputs["user_activity"] = retrieved_context
        current_outputs["activity_response"] = activity_answer
        current_outputs["executed_node"] = "user_activity"
        return {
            "retrieved_context": retrieved_context,
            "node_outputs": current_outputs,
            "final_response": activity_answer,
        }

    # Step 4D: Hybrid vector + lexical search & multi-signal reranking
    effective_query = state.get("resolved_query") or user_query
    query_limit = 1000 if (start_ts is not None or end_ts is not None) else 150
    records, rerank_meta = _search_across_knowledge_bases(
        kb_dirs=kb_dirs,
        search_query=search_query,
        app_name=app_filter,
        start_ts=start_ts,
        end_ts=end_ts,
        user_tz=user_tz,
        limit=query_limit,
        user_query=effective_query,
        detail_level=detail_level,
        enable_rerank=True,
        return_meta=True,
    )

    log(f"[UserActivityNode] Search retrieved {len(records)} relevant activity point(s) (reranked={rerank_meta.get('reranked')}, strategy={rerank_meta.get('strategy')}).")

    retrieved_context = {
        "found": len(records) > 0,
        "count": len(records),
        "records": records,
        "time_description": time_desc,
        "search_query": search_query,
        "app_filter": app_filter,
        "start_timestamp": start_ts,
        "end_timestamp": end_ts,
        "kbs_searched": [d.name for d in kb_dirs],
        "reranking": rerank_meta,
        "message": "Activities successfully retrieved." if records else "No matching activity records found.",
    }

    # Formulate factual activity response using low temperature (0.0)
    if not records:
        activity_answer = f"No screen activities were recorded for {time_desc}."
    else:
        activity_answer = _formulate_activity_response(
            user_name=user_profile.get("user_name", "User"),
            user_query=effective_query,
            time_desc=time_desc,
            records=records,
            detail_level=detail_level,
        )

    current_outputs = dict(state.get("node_outputs") or {})
    current_outputs["user_activity"] = retrieved_context
    current_outputs["activity_response"] = activity_answer
    current_outputs["executed_node"] = "user_activity"

    return {
        "retrieved_context": retrieved_context,
        "node_outputs": current_outputs,
        "final_response": activity_answer,
    }

