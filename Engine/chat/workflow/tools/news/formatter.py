from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List


def format_articles_summary(
    articles: List[Dict[str, Any]],
    context_label: str = "",
    operation: str = "top_headlines"
) -> str:
    """Formats retrieved GNews articles into clean, readable markdown for the user."""
    if not articles:
        label = f" for '{context_label}'" if context_label else ""
        return f"No news articles found{label}. Try broadening your search or checking a different category."

    header = f"### Top Headlines ({context_label}):" if context_label else "### Latest News Headlines:"
    lines = [header, ""]

    for i, art in enumerate(articles, 1):
        title = art.get("title", "Untitled").strip()
        source = art.get("source", {}).get("name", "Unknown Source")
        desc = art.get("description", "").strip()
        url = art.get("url", "").strip()
        published = art.get("publishedAt", "").strip()

        date_str = ""
        if published:
            try:
                clean_pub = published.replace("Z", "+00:00")
                dt = datetime.fromisoformat(clean_pub)
                date_str = dt.strftime("%b %d, %Y, %I:%M %p UTC")
            except Exception:
                date_str = published

        lines.append(f"{i}. **{title}** — *{source}*")
        if date_str:
            lines.append(f"   *{date_str}*")
        if desc:
            lines.append(f"   {desc}")
        if url:
            lines.append(f"   [Read Article]({url})")
        lines.append("")

    return "\n".join(lines).strip()

