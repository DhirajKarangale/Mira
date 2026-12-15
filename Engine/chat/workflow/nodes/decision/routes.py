from __future__ import annotations

# Extensible tool descriptions for routing
AVAILABLE_ROUTES = {
    "mira_assistant": (
        "User is asking questions about or interacting with MIRA (daily suggestions, viewing/refreshing/completing suggestions, "
        "API keys, configurations, user profile, engine workers, app permissions, Redis streams, databases, system health, "
        "architecture, modules, Engine, Vault, Memory, Operator, Message Broker, Client, scripts, voices, creator) "
        "or requesting to make changes or updates directly through chat."
    ),
    "user_activity": (
        "User is asking about their personal activities, screen time, past work history, "
        "applications opened (e.g. VS Code, Edge, Chrome, WhatsApp, Notepad), documents worked on, "
        "projects, daily progress, or past timeline (e.g. 'what did I work on today?', 'what was I doing yesterday?', "
        "'summarize my work between 9 AM and 5 PM', 'did I open Discord yesterday?', 'what project was I editing?')."
    ),
    "history_answer": (
        "User query is a follow-up, clarification, reformatting, or inquiry whose answer is already "
        "fully present in the current session's conversation history (e.g. 'which browser was that?', 'summarize that in 2 sentences', "
        "'how long was I in that meeting?', 'can you format that as a table?'). Does not require querying external vector database."
    ),
    "general_llm": (
        "General-purpose inquiry, coding help, explanations, facts, reasoning, greeting, chit-chat, "
        "math, writing assistance, or philosophical discussion that does NOT require querying the user's personal screen activity logs."
    ),
    "browser_automation": (
        "[Reserved Future Tool] Instructions to automate the web browser, click buttons, or scrape live web pages."
    ),
    "weather": (
        "User is asking about current weather conditions, weather forecasts, temperature, "
        "precipitation, rain, snowfall, humidity, wind speed, or meteorological forecasts for today or upcoming days."
    ),
    "news": (
        "User is asking about current news, latest news, breaking news, headlines, top stories, "
        "country-specific news, location/city news, category news (technology, business, sports, entertainment, health, science, world, politics), "
        "specific news topics, tags, or news from date ranges."
    ),
    "personal_data": (
        "User is asking directly about their stored personal information in MIRA Vault "
        "(their name, email, phone number, address, city, state, country, postal/PIN/ZIP code, "
        "latitude/longitude coordinates, timezone, role, or notes)."
    ),
    "location": (
        "User is asking to look up geographic locations, coordinates (latitude/longitude), "
        "reverse-geocode coordinates into an address, search postal/PIN/ZIP codes, "
        "find place timezones/elevations, or calculate distance between places (including from their own saved location)."
    ),
}

# Active routes supported in current deployment
ACTIVE_ROUTE_TARGETS = {
    "user_activity",
    "history_answer",
    "general_llm",
    "weather",
    "news",
    "personal_data",
    "location",
    "mira_assistant",
}

