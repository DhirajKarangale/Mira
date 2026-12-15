from __future__ import annotations

from datetime import datetime
from typing import Any, Dict

from llm import call_llm
from vault_logger import log, log_error

from ...shared import format_chat_history_turns, inherit_time_expression_from_history
from ...state import AgentState
from ...timezone_helper import resolve_user_timezone
from .heuristics import _fast_route_heuristic, _heuristic_fallback, _infer_detail_level
from .parser import _parse_decision_json
from .routes import ACTIVE_ROUTE_TARGETS, AVAILABLE_ROUTES


def decision_node(state: AgentState) -> Dict[str, Any]:
    """
    Step 2: Decision & Retrieval Planning Node.
    1. Fast heuristic routing (0ms) for high-confidence queries to eliminate redundant LLM call.
    2. Fallback to LLM intent classification with strict English language instruction.
    3. Plans retrieval parameters in a single step.
    """
    user_query = state.get("user_query", "").strip()
    chat_history = state.get("chat_history", [])
    user_profile = state.get("user_profile", {})
    user_name = user_profile.get("user_name", "User")
    user_tz = resolve_user_timezone(user_profile)
    now_in_tz = datetime.now(user_tz)
    now_str = now_in_tz.strftime("%Y-%m-%d %I:%M %p (%A)")

    log(f"[DecisionNode] Evaluating query for user '{user_name}': '{user_query[:80]}...'")

    # Fast heuristic routing bypass (0ms latency optimization)
    fast_route = _fast_route_heuristic(user_query, chat_history)
    if fast_route is not None:
        target_route, route_reasoning, default_plan = fast_route
        log(f"[DecisionNode] Fast heuristic bypass -> '{target_route}' ({route_reasoning})")
        detail_level = _infer_detail_level(user_query)

        forecast_days = None
        weather_location = None
        if target_route == "weather":
            from ...weather_tool import parse_forecast_days_from_query, parse_location_from_query
            forecast_days = parse_forecast_days_from_query(user_query, default=1)
            weather_location = parse_location_from_query(user_query)

        tool_params = {
            "search_query": None,
            "app_name": None,
            "time_expression": user_query,
            "forecast_days": forecast_days,
            "location": weather_location,
            "news_plan": None,
            "detail_level": detail_level,
            "resolved_query": user_query,
            "is_follow_up": default_plan.get("is_follow_up", False) if isinstance(default_plan, dict) else False,
            "can_answer_from_history": False,
        }
        if isinstance(default_plan, dict):
            tool_params.update(default_plan)

        return {
            "next_node": target_route,
            "decision_reasoning": route_reasoning,
            "is_follow_up": tool_params.get("is_follow_up", False),
            "can_answer_from_history": False,
            "detail_level": detail_level,
            "resolved_query": user_query,
            "retrieval_plan": default_plan,
            "tool_parameters": tool_params,
        }

    # Format recent history context for decision making (last 6 turns for fast context)
    history_str = format_chat_history_turns(
        chat_history,
        user_name=user_name,
        limit=6,
        empty_fallback="None (first turn in session)",
    )

    prompt = f"""Analyze the user query, recent history, and reference time to determine the route and retrieval parameters.

Reference Time: {now_str} (Timezone: {user_tz})
User Name: {user_name}

Recent Conversation History:
{history_str}

User Query: "{user_query}"

Routes:
- "mira_assistant": Questions or actions regarding MIRA (daily suggestions, viewing/refreshing/completing suggestions, API keys, configurations, user profile, Redis streams, databases, system health, architecture, code) or project modifications.
- "history_answer": Query answered directly from the conversation history above. ONLY use this when the conversation history ALREADY contains the complete answer (e.g. rephrasing, clarifying a specific fact already stated, summarizing prior text). DO NOT use this if the user is asking for more details, a detailed version, timestamps, full logs, or new information not explicitly present in the history text!
- "user_activity": Questions about user's personal screen activity, apps used, daily progress, or work history (including requests for detailed versions, expanded timelines, or specific timeframes of past activity).
- "weather": Weather conditions, forecasts, or temperature.
- "news": Recent headlines or news articles.
- "general_llm": General knowledge, coding, or chit-chat not requiring tools.

Return strictly a valid JSON object matching this schema:
{{
  "route": "mira_assistant" | "user_activity" | "history_answer" | "weather" | "news" | "general_llm",
  "reasoning": "<brief 1-sentence explanation in English>",
  "is_follow_up": <true | false>,
  "can_answer_from_history": <true | false>, // MUST be false if user is asking for more details, a detailed version, or logs not already in history!
  "detail_level": "overview" | "detailed" | "concise",
  "resolved_query": "<string in English>", // For follow-up queries, resolve reference (e.g. "give me detailed version" -> "Give me a detailed version of my activity on October 25th")
  "retrieval_plan": {{
    "search_query": "<string or null>",
    "app_name": "<string or null>",
    "time_expression": "<string or null>",
    "forecast_days": <integer or null>,
    "location": "<string or null>",
    "intent": "<INFORMATIONAL or MODIFICATION>",
    "news_plan": {{
      "operation": "top_headlines" | "search",
      "q": "<string or null>",
      "category": "<string or null>",
      "country": "<string or null>",
      "location": "<string or null>",
      "lang": "en",
      "sortby": "publishedAt" | "relevance",
      "time_expression": "<string or null>",
      "max_results": <integer or null>
    }}
  }}
}}
All values must be in English. Output only the JSON object with no surrounding text.
"""

    route = "general_llm"
    reasoning = "Default general route"
    is_follow_up = False
    can_answer_from_history = False
    detail_level = _infer_detail_level(user_query)
    resolved_query = user_query
    retrieval_plan: Dict[str, Any] = {}

    try:
        raw_response = call_llm(prompt, work="decision")
        parsed = _parse_decision_json(raw_response)
        if parsed and "route" in parsed:
            candidate_route = str(parsed["route"]).strip().lower()
            reasoning = parsed.get("reasoning", "Classified by LLM decision node")
            is_follow_up = bool(parsed.get("is_follow_up", False))
            can_answer_from_history = bool(parsed.get("can_answer_from_history", False))
            detail_level = str(parsed.get("detail_level") or detail_level).lower().strip()
            if detail_level not in ("overview", "detailed", "concise"):
                detail_level = _infer_detail_level(user_query)
            resolved_query = parsed.get("resolved_query") or user_query
            retrieval_plan = parsed.get("retrieval_plan") or {}

            # Route resolution
            if can_answer_from_history and candidate_route in ("history_answer", "user_activity") and chat_history:
                detail_terms = ("detailed", "in detail", "more detail", "more details", "expand", "breakdown", "timestamps", "full log", "full timeline", "everything i did")
                is_asking_more_detail = any(dt in user_query.lower() for dt in detail_terms) or detail_level == "detailed"
                if is_asking_more_detail:
                    route = "user_activity"
                    reasoning = "User is requesting detailed activity logs requiring Knowledge Base retrieval."
                    can_answer_from_history = False
                else:
                    route = "history_answer"
                    reasoning = "Can be answered directly from session conversation history."
            elif candidate_route in ACTIVE_ROUTE_TARGETS:
                route = candidate_route
            elif candidate_route in AVAILABLE_ROUTES:
                log(f"[DecisionNode] Route '{candidate_route}' is reserved for future tools. Routing to general_llm.")
                route = "general_llm"
                reasoning = f"Reserved tool '{candidate_route}' requested; handled by general assistant."
            else:
                route, reasoning = _heuristic_fallback(user_query, chat_history)
        else:
            route, reasoning = _heuristic_fallback(user_query, chat_history)
    except Exception as e:
        log_error(f"[DecisionNode] LLM decision call failed: {e}. Applying heuristic fallback.")
        route, reasoning = _heuristic_fallback(user_query, chat_history)

    # If routed to user_activity and time_expression is missing on a follow-up, inherit from recent user query
    if route == "user_activity":
        time_expr = retrieval_plan.get("time_expression")
        if (not time_expr or str(time_expr).lower() in ("none", "null", "")) and chat_history:
            inherited = inherit_time_expression_from_history(chat_history, user_query, now_in_tz)
            if inherited:
                time_expr = inherited
                retrieval_plan["time_expression"] = time_expr
                log(f"[DecisionNode] Inherited time_expression '{time_expr}' from previous user turn")
        if time_expr and (not resolved_query or resolved_query == user_query):
            resolved_query = f"{user_query} for {time_expr}"

    log(f"[DecisionNode] Final decision: route='{route}' (reasoning: {reasoning}, is_follow_up={is_follow_up}, detail={detail_level})")

    forecast_days = retrieval_plan.get("forecast_days")
    weather_location = retrieval_plan.get("location")
    if route == "weather":
        from ...weather_tool import parse_forecast_days_from_query, parse_location_from_query
        if forecast_days is None:
            try:
                forecast_days = parse_forecast_days_from_query(user_query)
            except Exception:
                forecast_days = 7
        if not weather_location:
            try:
                weather_location = parse_location_from_query(user_query)
            except Exception:
                weather_location = None

    news_plan = retrieval_plan.get("news_plan")
    if route == "news":
        try:
            from ...news_tool import plan_news_query
            news_plan = plan_news_query(user_query, user_profile, llm_plan=news_plan)
        except Exception:
            pass

    tool_params = {
        "search_query": retrieval_plan.get("search_query"),
        "app_name": retrieval_plan.get("app_name"),
        "time_expression": retrieval_plan.get("time_expression") or user_query,
        "forecast_days": forecast_days,
        "location": weather_location,
        "news_plan": news_plan,
        "detail_level": detail_level,
        "resolved_query": resolved_query,
        "is_follow_up": is_follow_up,
        "can_answer_from_history": can_answer_from_history,
        "intent": retrieval_plan.get("intent", "INFORMATIONAL"),
    }

    return {
        "next_node": route,
        "decision_reasoning": reasoning,
        "is_follow_up": is_follow_up,
        "can_answer_from_history": can_answer_from_history,
        "detail_level": detail_level,
        "resolved_query": resolved_query,
        "retrieval_plan": retrieval_plan,
        "tool_parameters": tool_params,
    }

