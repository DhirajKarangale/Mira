from __future__ import annotations

from typing import Any, Dict

from vault_logger import log_error


def synthesize_weather_response(
    user_query: str,
    structured_data: Dict[str, Any],
    location_name: str,
) -> str:
    """
    Synthesizes a short, natural, conversational, and to-the-point weather answer
    tailored strictly to the user's specific query using LLM.
    Avoids stiff robotic templates and verbose data dumping.
    """
    cur = structured_data.get("current") or {}
    cur_cond = cur.get("condition", "Unknown")
    cur_temp = cur.get("temperature_celsius")
    cur_app = cur.get("apparent_temperature_celsius")
    cur_hum = cur.get("relative_humidity_percent")
    cur_wind = cur.get("wind_speed_kmh")
    cur_rain = cur.get("rain_mm") or cur.get("precipitation_mm", 0.0)

    daily = structured_data.get("daily") or []
    daily_lines = []
    for d in daily[:7]:
        daily_lines.append(
            f"- {d.get('day', d.get('date'))}: {d.get('condition')}, High: {round(d.get('temp_max_celsius', 0))}°C, "
            f"Low: {round(d.get('temp_min_celsius', 0))}°C, Rain chance: {d.get('precipitation_probability_percent', 0)}%"
        )
    daily_summary = "\n".join(daily_lines) if daily_lines else "None available."

    short_loc = location_name.split(",")[0].strip() if location_name else "your area"

    # Only present feels-like when noticeably different (>= 2°C difference and rounded values differ)
    temp_val = round(cur_temp) if cur_temp is not None else None
    app_val = round(cur_app) if cur_app is not None else None
    diff = abs(cur_app - cur_temp) if (cur_temp is not None and cur_app is not None) else 0.0
    has_significant_feels_like = (temp_val != app_val) and (diff >= 2.0)

    temp_line = f"- Temperature: {temp_val}°C" if temp_val is not None else "- Temperature: Unknown"
    if has_significant_feels_like:
        temp_line += f" (Feels noticeably different at ~{app_val}°C due to conditions)"

    prompt = f"""You are MIRA.

User Query: "{user_query}"
Location: {short_loc}

Verified Weather Data:
Current: {cur_cond}, {temp_line.lstrip('- ')}, Humidity: {cur_hum}%, Wind: {cur_wind} km/h, Rain: {cur_rain} mm
Daily Forecast:
{daily_summary}

Instructions:
1. Respond strictly to the user's query with a short, simple, and precise answer.
2. Rely solely on the verified weather data above. Never invent, extrapolate, or hallucinate temperatures, precipitation, or conditions.
3. Do not include extra information, unsolicited suggestions, or unrelated content.
4. Never mention "feels like" unless an apparent temperature is explicitly provided above.
5. Respond strictly in English.

Answer:"""
    try:
        from llm import call_llm
        resp = call_llm(prompt, work="general").strip()
        if resp and "The AI request could not be completed" not in resp:
            return resp
    except Exception as e:
        log_error(f"[WeatherTool] LLM weather synthesis failed: {e}")

    # Deterministic natural fallback
    q_low = user_query.lower()
    cur_t_str = f"{temp_val}°C" if temp_val is not None else "--"
    app_t_str = f", feeling like {app_val}°C" if has_significant_feels_like else ""
    cond_str = (cur_cond or "clear").lower()

    if any(k in q_low for k in ("tomorrow",)):
        if len(daily) > 1:
            tm = daily[1]
            return f"Tomorrow in {short_loc}, expect {tm.get('condition', 'clear').lower()} skies with a high of {round(tm.get('temp_max_celsius', 0))}°C and a {tm.get('precipitation_probability_percent', 0)}% chance of rain."

    if any(k in q_low for k in ("rain", "raining", "drizzle", "precipitation")):
        p_prob = daily[0].get("precipitation_probability_percent", 0) if daily else 0
        if cur_rain > 0 or p_prob >= 30:
            return f"Rain is likely in {short_loc} today with about a {p_prob}% chance of precipitation."
        return f"No significant rain is expected in {short_loc} today (about a {p_prob}% chance)."

    return f"It's about {cur_t_str} and {cond_str} in {short_loc} right now{app_t_str}."

