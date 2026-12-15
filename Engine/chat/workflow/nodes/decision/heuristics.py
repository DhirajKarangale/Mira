from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from ....mira_assistant.detection import detect_mira_query
from ...tools.location.parsers import is_location_api_query, parse_location_action_from_query
from ...tools.personal_data.parsers import infer_requested_personal_fields, is_personal_data_query

logger = logging.getLogger("mira.engine.chat.workflow.decision")


def _fast_route_heuristic(query: str, chat_history: List[Dict[str, Any]]) -> Optional[Tuple[str, str, Dict[str, Any]]]:
    """
    High-confidence 0ms routing heuristic that skips the decision LLM call entirely
    for unambiguous queries, reducing end-to-end response latency by 2-4 seconds.
    """
    q = query.strip().lower()
    clean_q = re.sub(r'[^\w\s]', '', q).strip()

    # Check for personal activity terms
    activity_words = (
        "what did i", "what was i", "what i did", "what i was", "what i worked on",
        "my activity", "my activities", "my work", "my screen", "screen time",
        "did i open", "did i use", "was i using", "detailed version", "give me detailed",
        "more details", "detailed timeline", "my day", "what was on my screen"
    )
    is_activity_query = any(w in q for w in activity_words)

    # 1. Pure conversational chit-chat / greetings / farewells / thanks (even if addressing MIRA by name)
    clean_no_mira = re.sub(r'\b(mira|meera)\b', '', clean_q).strip()
    clean_no_mira = re.sub(r'\s+', ' ', clean_no_mira)
    pure_greetings = {
        "hello", "hi", "hey", "good morning", "good afternoon", "good evening",
        "how are you", "how are you doing", "hows it going", "how is it going",
        "whats up", "what's up", "wassup",
        "thanks", "thank you", "bye", "goodbye", "cool", "ok", "okay", "awesome", "great", "nice",
        "hey there", "hi there", "hello there"
    }
    remainder = re.sub(r'^(hello|hi|hey|good morning|good afternoon|good evening)\b', '', clean_no_mira).strip()
    is_greeting = (
        clean_q in pure_greetings
        or clean_no_mira in pure_greetings
        or (remainder in pure_greetings or remainder in {"there", "buddy", "friend", ""})
    )
    if is_greeting and not is_activity_query:
        # If greeting does not contain specific system commands/technical inquiries
        technical_tokens = ("redis", "vault", "broker", "suggestion", "key", "config", "stream", "database", "weather", "news", "who are you", "what are you")
        if not any(k in q for k in technical_tokens):
            return "general_llm", "Fast heuristic: Conversational greeting/chit-chat", {}

    # 2. Unambiguous weather query (when not asking about past personal activity or MIRA keys)
    weather_terms = ("weather", "forecast", "temperature", "is it raining", "will it rain", "rain forecast", "how hot is it", "how cold is it")
    is_weather_key = any(k in q for k in ("weather key", "weather api key", "weather_config"))
    if not is_activity_query and not is_weather_key and any(w in q for w in weather_terms):
        return "weather", "Fast heuristic: Weather query", {}

    # 3. Unambiguous news query (when not asking about past personal activity or MIRA keys)
    news_terms = ("top headlines", "latest news", "breaking news", "tech news", "sports news", "business news", "world news", "current headlines", "news about", "news in", "news today", "today's news")
    is_news_key = any(k in q for k in ("gnews key", "news key", "gnews api key", "gnews_config"))
    if not is_activity_query and not is_news_key and (any(n in q for n in news_terms) or re.search(r'\b(headlines?|breaking\s+news|top\s+stories)\b', q)):
        return "news", "Fast heuristic: News query", {}

    # 4. Check for MIRA query or project modification request (0ms fast path)
    if not is_activity_query:
        try:
            mira_match = detect_mira_query(query, chat_history)
            if mira_match is not None:
                return mira_match
        except Exception as e:
            logger.debug(f"[DecisionNode] Fast MIRA heuristic check notice: {e}")

    # 5. Unambiguous personal activity query
    if is_activity_query:
        return "user_activity", "Fast heuristic: Personal activity query", {}

    # 5.5. Unambiguous user personal data lookup (email, phone, address, postal code, coordinates, name, timezone)
    if is_personal_data_query(query):
        return (
            "personal_data",
            "Fast heuristic: Personal data lookup",
            {
                "needs_personal_data": True,
                "personal_fields": infer_requested_personal_fields(query),
            },
        )

    # 5.6. Unambiguous Location API query (geocoding, reverse geocoding, PIN/postal lookup, distance)
    if is_location_api_query(query):
        loc_plan = parse_location_action_from_query(query)
        return (
            "location",
            f"Fast heuristic: Location API query ({loc_plan.get('action', 'search')})",
            {
                "needs_location_tool": True,
                "location_plan": loc_plan,
            },
        )

    # 6. Unambiguous general technical / coding / comparison query
    coding_pattern = r'\b(write|create|implement|give me|show me|how to)\s+(a\s+)?([a-z]+\s+)?(python|javascript|typescript|c\+\+|java|go|rust|sql|html|css|code|function|script|algorithm|regex|query|program|implement|build)\b'
    comp_pattern = r'\b(which\s+(?:llm|model|framework|language|tool|one)?\s*(?:is|are)\s+better|difference\s+between|compare\s+|versus|\bvs\b)'
    if not is_activity_query and not chat_history:
        if re.search(coding_pattern, q) or re.search(comp_pattern, q):
            return "general_llm", "Fast heuristic: Technical / coding / comparison query", {}

    # 5. Explanatory / informational questions
    has_news_kw = any(k in q for k in ("news", "headline", "headlines", "breaking", "article", "articles"))
    explanation_starters = (
        "can you tell me about", "tell me about", "explain why", "why did", "why do",
        "what is the reason", "how come", "what happened to", "what happened with",
        "explain how", "what is the capital", "calculate ", "solve "
    )
    if not is_activity_query and not has_news_kw and not chat_history and any(q.startswith(p) for p in explanation_starters):
        return "general_llm", "Fast heuristic: General explanation / informational query", {}

    return None



def _infer_detail_level(query: str) -> str:
    """Deterministic rule to determine expected detail level from query terms."""
    q = query.lower().strip()
    detailed_terms = [
        "in detail", "detailed", "full details", "all details",
        "step by step", "complete timeline", "minute by minute",
        "everything i did", "full breakdown"
    ]
    if any(t in q for t in detailed_terms):
        return "detailed"

    overview_terms = [
        "what did i do", "what was i doing", "what have i done", "what i did",
        "overview", "summarize", "summary", "my day", "my activity", "my activities", "my work"
    ]
    if any(t in q for t in overview_terms):
        return "overview"

    concise_terms = [
        "which", "what time", "how long", "where was", "who was", "is it",
        "what file", "which app", "what website", "did i open", "did i use",
        "was i using", "was i in", "did i visit"
    ]
    if any(q.startswith(t) or f" {t} " in f" {q} " for t in concise_terms):
        return "concise"

    return "overview"


def _is_pure_conversational(query: str) -> bool:
    """Detects simple greetings or chit-chat queries that require zero external retrieval."""
    q = query.strip().lower()
    greetings = {
        "hello", "hi", "hey", "good morning", "good afternoon", "good evening",
        "how are you", "who are you", "what can you do", "thanks", "thank you",
        "bye", "goodbye", "cool", "ok", "okay", "awesome", "great", "nice"
    }
    clean_q = re.sub(r'[^\w\s]', '', q).strip()
    return clean_q in greetings or any(clean_q.startswith(g + " ") for g in ("hello", "hi", "hey"))



def _heuristic_fallback(query: str, chat_history: Optional[List[Dict[str, Any]]] = None) -> Tuple[str, str]:
    """Deterministic rule-based backup in case LLM is completely unavailable."""
    q = query.strip().lower()
    q = re.sub(r'\byeste?r[ad]{1,2}y\b', 'yesterday', q)
    q = re.sub(r'\btod[ay]{1,2}\b', 'today', q)

    # 1. Common greetings
    if _is_pure_conversational(q):
        return "general_llm", "Conversational greeting or chit-chat"

    # 2. MIRA indicators
    if any(w in q for w in ("mira", "vault", "message broker", "operator", "redis stream")):
        return "mira_assistant", "Heuristic matched MIRA keyword"

    # 3. Follow-up indicators if chat history exists
    if chat_history and len(chat_history) > 0:
        follow_up_phrases = ["which one", "which browser", "what about that", "summarize that", "can you summarize", "in 2 sentences", "what time was that"]
        if any(p in q for p in follow_up_phrases):
            return "history_answer", "Heuristic matched follow-up phrase on existing history"

    # 4. Weather indicators
    weather_phrases = [
        "weather", "forecast", "temperature outside", "is it raining",
        "will it rain", "is it going to rain", "chance of rain", "how hot is it",
        "how cold is it", "rain forecast", "snow forecast", "is it snowing",
        "wind speed outside", "humidity outside", "weather report",
        "weather update", "current weather", "what's the weather", "what is the weather",
    ]
    if any(p in q for p in weather_phrases):
        return "weather", "Heuristic matched weather inquiry phrase"

    # 5. News indicators
    news_phrases = [
        "news", "headlines", "headline", "top stories", "breaking news",
        "current events", "latest news", "tech news", "sports news",
        "business news", "world news", "news update", "news briefing",
        "daily news", "in the news", "what's the news", "what is the news"
    ]
    if any(p in q for p in news_phrases):
        return "news", "Heuristic matched news inquiry phrase"

    # 6. Explicit activity phrases
    activity_phrases = [
        "what did i do", "what was i doing", "what i did", "what i worked on",
        "did i open", "did i use", "was i using", "did i work",
        "my activity", "my activities", "my work", "my screen", "my day",
        "screen activities", "screen activity", "screen time",
        "work summary", "activity summary", "summarize my",
        "what was on my screen", "work history", "activity history",
        "what did i",
    ]
    for phrase in activity_phrases:
        if phrase in q:
            return "user_activity", f"Heuristic matched activity phrase '{phrase}'"

    # 6.5. Personal data lookup fallback
    if is_personal_data_query(query):
        return "personal_data", "Heuristic matched user personal data query"

    # 6.6. Location API lookup fallback
    if is_location_api_query(query):
        return "location", "Heuristic matched location API query"

    # 7. Time indicators with self-reference ('i', 'my', 'me')
    words = re.findall(r'\b\w+\b', q)
    has_self = any(w in words for w in ("i", "my", "me", "we"))
    has_time = any(t in q for t in ("yesterday", "today", "morning", "afternoon", "evening", "tonight", "last week", "last month", "past week", "between", "after", "before"))
    if has_self and has_time:
        return "user_activity", "Heuristic matched self-reference with time expression"

    return "general_llm", "Heuristic defaulted to general LLM"