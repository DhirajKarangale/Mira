from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import logging
import re
from typing import Any, Dict, List, Set

from chat.workflow.timezone_helper import resolve_user_timezone
from vault_logger import log_error

logger = logging.getLogger("mira.engine.daily_suggestions.suggestions_section")


def retrieve_rich_activity_signals(user_profile: Dict[str, Any]) -> Dict[str, Any]:
    """
    Queries Activity Knowledge Base (past 48 hours) and performs deep contextual analysis:
      1. Ongoing projects, workspaces, repos, and active codebases.
      2. In-flight files and active implementation topics (ranked by recency & frequency).
      3. Evidence of frustration / specific errors (e.g. build errors, charmap/tracebacks).
      4. Chronological session timeline prioritizing today's most recent sessions.
    """
    default_signals = {
        "activity_summary": "No screen activity recorded in the past 2 days.",
        "ongoing_work": [],
        "active_files_detail": [],
        "active_apps": [],
        "context_switching": {"detected": False, "evidence": "Single-focus or minimal activity."},
        "frustration": {"detected": False, "evidence": "No frustration or recurring error patterns detected."},
        "learning": {"detected": False, "topics": [], "evidence": "No documentation lookups or learning gaps observed."},
        "reminders": {"detected": False, "items": [], "evidence": "No pending reminders."},
        "most_recent_session": "None",
        "has_activity": False,
    }

    try:
        from chat.workflow.user_activity_node import (
            _find_relevant_knowledge_bases,
            _search_across_knowledge_bases,
        )
    except Exception as e:
        logger.debug(f"[SuggestionsSection] Could not import user_activity_node: {e}")
        return default_signals

    user_tz = resolve_user_timezone(user_profile)
    now_in_tz = datetime.now(user_tz)
    now_utc = datetime.now(timezone.utc)
    start_ts = int(now_utc.timestamp()) - 172800  # 48 hours
    end_ts = int(now_utc.timestamp())

    try:
        kb_dirs = _find_relevant_knowledge_bases(start_ts, end_ts, user_tz)
        if not kb_dirs:
            return default_signals

        records = _search_across_knowledge_bases(
            kb_dirs=kb_dirs,
            search_query=None,
            app_name=None,
            start_ts=start_ts,
            end_ts=end_ts,
            user_tz=user_tz,
            limit=500,
        )
        if not records:
            return default_signals

        # Sort descending (newest first)
        records_desc = sorted(records, key=lambda x: x.get("timestamp", 0), reverse=True)
        today_date = now_in_tz.date()

        # 1. Extract active files with recency & frequency tracking
        path_pattern = re.compile(
            r'([a-zA-Z0-9_\-\.\/\\]+\.(?:py|tsx?|jsx?|rs|go|java|cpp|html|css|json|sql|md|txt|ya?ml|toml))',
            re.IGNORECASE
        )
        file_stats: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
            "count": 0,
            "last_seen_ts": 0,
            "last_seen_fmt": "",
            "actions": [],
            "is_today": False,
        })

        for r in records_desc:
            ts = r.get("timestamp", 0)
            ts_fmt = r.get("timestamp_formatted", "")
            txt = (r.get("summarized_text") or "").strip()
            is_today = (datetime.fromtimestamp(ts, tz=user_tz).date() == today_date)

            for m in path_pattern.findall(txt):
                fname = m.replace("\\", "/").split("/")[-1]
                # Filter out generic system files or noise
                if fname.lower() in ("python.exe", "schema.sql", "package.json", "tsconfig.json", "index.html") and len(fname) < 5:
                    continue
                if len(fname) > 3 and not fname.startswith("http") and not fname.isdigit():
                    fs = file_stats[fname]
                    fs["count"] += 1
                    if is_today:
                        fs["is_today"] = True
                    if ts > fs["last_seen_ts"]:
                        fs["last_seen_ts"] = ts
                        fs["last_seen_fmt"] = ts_fmt
                    if len(fs["actions"]) < 3 and len(txt) > 30:
                        fs["actions"].append(txt[:140])

        # Rank files: today's files first, then last_seen_ts, then frequency
        sorted_files = sorted(
            file_stats.items(),
            key=lambda x: (x[1]["is_today"], x[1]["last_seen_ts"], x[1]["count"]),
            reverse=True
        )

        ongoing_work: List[str] = []
        active_files_detail: List[str] = []
        for fname, d in sorted_files[:7]:
            act_snippet = d["actions"][0] if d["actions"] else "Active workspace file"
            clean_snip = re.sub(r'\s+', ' ', act_snippet).strip()
            ongoing_work.append(f"`{fname}` ({clean_snip})")
            active_files_detail.append(fname)

        # 2. Extract specific active errors encountered
        error_patterns = [
            re.compile(r'(?:UnicodeEncodeError|SyntaxError|TypeError|ImportError|AttributeError)[^\n\.]*', re.IGNORECASE),
            re.compile(r'(?:traceback|build failed|compilation error|failed test)[^\n\.]*', re.IGNORECASE),
        ]
        active_errors: List[str] = []
        for r in records_desc[:60]:
            txt = r.get("summarized_text") or ""
            for ep in error_patterns:
                for em in ep.findall(txt):
                    clean = re.sub(r'\s+', ' ', em).strip()
                    if len(clean) > 8 and clean not in active_errors:
                        active_errors.append(clean)
                        if len(active_errors) >= 3:
                            break

        frustration_detected = bool(active_errors)
        if frustration_detected:
            frust_evidence = f"Specific error(s) encountered in recent sessions: {'; '.join(active_errors[:2])}"
        else:
            frust_evidence = "No frustration or recurring error patterns detected."

        frustration_data = {
            "detected": frustration_detected,
            "evidence": frust_evidence,
            "advice_needed": frustration_detected,
        }

        # 3. Active apps
        active_apps = list({r.get("app_name", "").strip() for r in records_desc[:60] if r.get("app_name")})

        # 4. Context switching
        ctx_detected = len(active_apps) >= 5 and len(sorted_files) >= 6
        ctx_switching_data = {
            "detected": ctx_detected,
            "evidence": "Toggling across multiple active files and tools in recent workflow." if ctx_detected else "Focused, continuous workflow on primary workspace.",
        }

        # 5. Build chronological timeline prioritizing today's most recent sessions
        timeline_lines: List[str] = []
        seen_sessions: Set[str] = set()

        for r in records_desc:
            app = r.get("app_name", "App")
            ts_fmt = r.get("timestamp_formatted", "")
            txt = (r.get("summarized_text") or "").strip()
            if not txt:
                continue
            key = f"{app}_{txt[:50].lower()}"
            if key in seen_sessions:
                continue
            seen_sessions.add(key)
            clean_txt = re.sub(r'\s+', ' ', txt)
            timeline_lines.append(f"- [{ts_fmt}] {app}: {clean_txt[:160]}")
            if len(timeline_lines) >= 15:
                break

        timeline_lines.reverse()
        activity_summary = "\n".join(timeline_lines)
        most_recent_session = timeline_lines[-1] if timeline_lines else "None"

        # 6. Learning & Skill Opportunities Analysis
        learning_keywords = (
            "docs.", "stackoverflow.com", "developer.mozilla.org", "tutorial",
            "documentation", "api reference", "cheatsheet", "how to"
        )
        researched_topics: Set[str] = set()
        tech_terms = ("fastapi", "react", "typescript", "python", "rust", "tailwind", "qdrant", "docker", "sqlite", "sqlcipher", "vite", "redis")
        for r in records_desc:
            txt = str(r.get("summarized_text") or "").lower()
            if any(lk in txt for lk in learning_keywords):
                for tt in tech_terms:
                    if tt in txt:
                        researched_topics.add(tt.capitalize())

        learning_detected = bool(researched_topics)
        learning_data = {
            "detected": learning_detected,
            "topics": sorted(researched_topics),
            "evidence": f"Researched documentation/troubleshooting for: {', '.join(sorted(researched_topics))}" if learning_detected else "No documentation lookups or learning gaps observed.",
        }

        # 7. Reminders Analysis (hackathons, job portals, pull requests)
        reminder_items: List[str] = []
        for r in records_desc:
            txt = str(r.get("summarized_text") or "")
            t_low = txt.lower()
            if any(k in t_low for k in ("hackathon", "devpost.com", "unstop.com")):
                reminder_items.append("Follow up on hackathon / dev competition exploration")
                break
            if any(k in t_low for k in ("pull request", "draft pr", "release.yml")):
                reminder_items.append("Review or submit pending pull request")
                break
            if "prompts.txt" in t_low:
                reminder_items.append("Review packaging requirements in prompts.txt")
                break

        reminders_detected = bool(reminder_items)
        reminders_data = {
            "detected": reminders_detected,
            "items": reminder_items,
            "evidence": "; ".join(reminder_items) if reminders_detected else "No pending external reminders.",
        }

        return {
            "activity_summary": activity_summary,
            "ongoing_work": ongoing_work,
            "active_files_detail": active_files_detail,
            "active_errors": active_errors,
            "active_apps": active_apps,
            "context_switching": ctx_switching_data,
            "frustration": frustration_data,
            "learning": learning_data,
            "reminders": reminders_data,
            "most_recent_session": most_recent_session,
            "has_activity": True,
        }
    except Exception as e:
        log_error(f"[SuggestionsSection] Error analyzing rich activity signals: {e}")
        return default_signals


def retrieve_recent_user_activity(user_profile: Dict[str, Any]) -> str:
    """
    Backward-compatible wrapper retrieving user activity from the past 48 hours.
    """
    signals = retrieve_rich_activity_signals(user_profile)
    return signals.get("activity_summary") or ""

