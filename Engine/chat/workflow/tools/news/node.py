from __future__ import annotations

from typing import Any, Dict

from config import get_user_profile
from vault_logger import log, log_error

from ...state import AgentState
from .constants import DEFAULT_ARTICLES, DEFAULT_COUNTRY, DEFAULT_LANG
from .formatter import format_articles_summary
from .gnews_client import fetch_news_from_gnews
from .planner import plan_news_query


def news_node(state: AgentState) -> Dict[str, Any]:
    """
    Step 3 (Tool Node): Dynamic News LangGraph Node.
    Invoked when Decision Node routes to 'news'.
    Interprets user intent, plans query parameters, queries GNews API,
    and returns formatted news articles.
    """
    user_query = state.get("user_query", "").strip()
    user_profile = state.get("user_profile") or get_user_profile() or {}
    tool_params = state.get("tool_parameters") or {}
    llm_plan = tool_params.get("news_plan")

    # 1. Plan news query parameters
    plan = plan_news_query(user_query, user_profile, llm_plan=llm_plan)
    log(f"[NewsNode] Executing news plan: {plan}")

    # 2. Execute GNews API call
    res = fetch_news_from_gnews(
        operation=plan.get("operation", "top_headlines"),
        q=plan.get("q"),
        category=plan.get("category"),
        country=plan.get("country"),
        lang=plan.get("lang", DEFAULT_LANG),
        max_results=plan.get("max", DEFAULT_ARTICLES),
        page=plan.get("page", 1),
        in_fields=plan.get("in"),
        from_date=plan.get("from"),
        to_date=plan.get("to"),
        sortby=plan.get("sortby", "publishedAt"),
        nullable=plan.get("nullable"),
        truncate=plan.get("truncate"),
    )

    # 3. Format response summary
    context_label = plan.get("context_label") or (plan.get("country") or DEFAULT_COUNTRY).upper()
    articles = res.get("articles", [])
    if res.get("success") and articles:
        summary_text = format_articles_summary(
            articles,
            context_label=context_label,
            operation=plan.get("operation", "top_headlines")
        )
    else:
        # Fallback to LLM knowledge synthesis so user receives a direct, comprehensive answer
        log(f"[NewsNode] No direct news articles retrieved (success={res.get('success')}). Synthesizing answer via LLM for query: '{user_query}'")
        fallback_prompt = f"""You are MIRA.

User Query: "{user_query}"

Live news article search did not return direct matches.

Instructions:
1. Respond strictly to the user's query with a short, simple, and precise answer based on confirmed knowledge.
2. Do not include extra information, unsolicited suggestions, or unrelated content.
3. Do not hallucinate or invent breaking events, live scores, stock prices, or recent dates.
4. If live news is not available, state clearly that live updates were not retrieved for this query.
5. Respond strictly in English.

Response:"""
        try:
            from llm import call_llm
            llm_answer = call_llm(fallback_prompt, work="general")
            if llm_answer and llm_answer.strip():
                summary_text = llm_answer.strip()
            else:
                summary_text = "No current news articles were found matching your query."
        except Exception as e:
            log_error(f"[NewsNode] Fallback LLM generation failed: {e}")
            summary_text = "No current news articles were found matching your query. Please try broadening your search terms."

    current_outputs = dict(state.get("node_outputs") or {})
    current_outputs["news_response"] = summary_text
    current_outputs["news_articles"] = res.get("articles", [])
    current_outputs["news_data"] = {
        "operation": plan.get("operation"),
        "total_articles": res.get("total_articles", 0),
        "articles": res.get("articles", []),
        "plan": plan,
    }
    current_outputs["executed_node"] = "news"

    return {
        "node_outputs": current_outputs,
        "final_response": summary_text,
    }
