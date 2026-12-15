from __future__ import annotations

import logging
import math
import os
import re
import threading
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("mira.engine.chat.workflow.user_activity.reranker")

DEFAULT_RERANKER_MODELS: Tuple[str, ...] = (
    "BAAI/bge-reranker-base",
    "BAAI/bge-reranker-v2-m3",
    "cross-encoder/ms-marco-MiniLM-L-6-v2",
)

_CROSS_ENCODER_LOCK = threading.RLock()
_CROSS_ENCODER_INSTANCE: Optional[Any] = None
_CROSS_ENCODER_CHECKED: bool = False
_CROSS_ENCODER_MODEL_USED: Optional[str] = None

# Common application aliases for normalizing query <-> Qdrant app_name
APP_ALIASES: Dict[str, Tuple[str, ...]] = {
    "visual studio code": ("vs code", "vscode", "code", "code.exe"),
    "vs code": ("visual studio code", "vscode", "code", "code.exe"),
    "google chrome": ("chrome", "chrome.exe"),
    "chrome": ("google chrome", "chrome.exe"),
    "microsoft edge": ("edge", "msedge", "msedge.exe"),
    "edge": ("microsoft edge", "msedge", "msedge.exe"),
    "antigravity": ("antigravity ide", "antigravity.exe"),
    "windows terminal": ("terminal", "powershell", "pwsh", "cmd", "wt"),
    "powershell": ("windows terminal", "pwsh", "terminal"),
    "discord": ("discord.exe",),
    "whatsapp": ("whatsapp.exe",),
    "notepad": ("notepad.exe",),
}

_QUERY_STOPWORDS: Set[str] = {
    "what", "whats", "what's", "when", "where", "which", "who", "how", "did", "do",
    "does", "was", "were", "is", "are", "am", "be", "been", "being", "have", "has",
    "had", "i", "my", "me", "we", "our", "the", "a", "an", "and", "or", "but", "in",
    "on", "at", "to", "for", "of", "with", "from", "by", "about", "as", "into",
    "between", "before", "after", "during", "today", "yesterday", "tomorrow",
    "morning", "afternoon", "evening", "night", "tonight", "last", "past", "this",
    "week", "month", "day", "days", "hour", "hours", "minute", "minutes", "time",
    "activity", "activities", "work", "worked", "working", "doing", "done", "screen",
    "timeline", "summary", "summarize", "detail", "details", "detailed", "overview",
    "full", "everything", "show", "tell", "give", "please", "can", "you", "could",
    "open", "opened", "use", "used", "using", "visit", "visited", "session", "sessions",
    "app", "apps", "application", "applications", "any", "anything", "something",
    "version", "breakdown", "expand", "expanded", "step", "log", "logs", "record", "records",
    "today's", "yesterday's", "activity's", "info", "information", "explain", "list",
}

_BROAD_ACTIVITY_QUERIES: Set[str] = {
    "", "none", "null", "all", "all activity", "activity", "user activity",
    "user computer activity", "what have i done", "what did i do", "what was i doing",
    "work", "history", "my day", "my work", "my activity", "my activities",
}

_LOW_INFO_PHRASES: Tuple[str, ...] = (
    "specific activity is unclear",
    "cannot be determined from the available text",
    "no specific activity",
)


def _is_model_cached_locally(model_name: str) -> bool:
    if os.path.isdir(model_name):
        return os.path.exists(os.path.join(model_name, "config.json"))
    try:
        from huggingface_hub import try_to_load_from_cache

        cfg = try_to_load_from_cache(model_name, "config.json")
        if not (cfg and isinstance(cfg, str) and os.path.exists(cfg)):
            return False
        weights = (
            try_to_load_from_cache(model_name, "model.safetensors")
            or try_to_load_from_cache(model_name, "pytorch_model.bin")
        )
        return bool(weights and isinstance(weights, str) and os.path.exists(weights))
    except Exception:
        return False


def initialize_reranker_model(model_name: Optional[str] = None, allow_download: bool = False) -> bool:
    """
    Loads a local CrossEncoder reranker model if cached (or downloads if allow_download=True).
    Never forces unexpected network downloads during offline execution or tests.
    """
    global _CROSS_ENCODER_INSTANCE, _CROSS_ENCODER_CHECKED, _CROSS_ENCODER_MODEL_USED

    with _CROSS_ENCODER_LOCK:
        if _CROSS_ENCODER_INSTANCE is not None:
            return True

        env_model = os.getenv("MIRA_RERANKER_MODEL", "").strip()
        candidates = [model_name] if model_name else ([env_model] if env_model else list(DEFAULT_RERANKER_MODELS))

        for cand in candidates:
            if not cand:
                continue
            if not allow_download and not _is_model_cached_locally(cand):
                continue
            try:
                from sentence_transformers import CrossEncoder

                _CROSS_ENCODER_INSTANCE = CrossEncoder(
                    cand,
                    local_files_only=not allow_download,
                )
                _CROSS_ENCODER_MODEL_USED = cand
                _CROSS_ENCODER_CHECKED = True
                logger.info(f"[UserActivityReranker] Loaded CrossEncoder model '{cand}'")
                return True
            except Exception as e:
                logger.debug(f"[UserActivityReranker] Could not load CrossEncoder '{cand}': {e}")

        _CROSS_ENCODER_CHECKED = True
        return False


def get_cached_cross_encoder() -> Optional[Any]:
    """Returns loaded CrossEncoder if locally cached/available, else None."""
    global _CROSS_ENCODER_CHECKED
    if _CROSS_ENCODER_INSTANCE is not None:
        return _CROSS_ENCODER_INSTANCE
    if _CROSS_ENCODER_CHECKED:
        return None
    if os.getenv("MIRA_DISABLE_CROSS_ENCODER", "").strip().lower() in ("1", "true", "yes"):
        _CROSS_ENCODER_CHECKED = True
        return None
    initialize_reranker_model(allow_download=False)
    return _CROSS_ENCODER_INSTANCE


def get_reranker_status() -> Dict[str, Any]:
    return {
        "hybrid_reranker_enabled": True,
        "cross_encoder_active": _CROSS_ENCODER_INSTANCE is not None,
        "cross_encoder_model": _CROSS_ENCODER_MODEL_USED,
    }


def tokenize_for_rerank(text: str, remove_stopwords: bool = True) -> List[str]:
    """Tokenizes text into lowercase terms preserving filenames, identifiers, and error tokens."""
    if not text:
        return []
    raw_tokens = re.findall(r"[a-zA-Z0-9_.\-/]{2,}", text.lower())
    cleaned: List[str] = []
    for tok in raw_tokens:
        t = tok.strip("._-/")
        if len(t) < 2:
            continue
        if remove_stopwords and t in _QUERY_STOPWORDS:
            continue
        cleaned.append(t)
        # Split compound identifiers (e.g. location_tool.py -> location, tool, py)
        if any(sep in t for sep in ("_", ".", "-", "/")):
            parts = [p for p in re.split(r"[_\.\-/]+", t) if len(p) >= 2 and (not remove_stopwords or p not in _QUERY_STOPWORDS)]
            cleaned.extend(parts)
    return cleaned


def is_focused_activity_query(
    query: Optional[str],
    search_query: Optional[str] = None,
    app_name: Optional[str] = None,
) -> bool:
    """
    Determines whether a user activity query asks for specific topics/apps/entities
    (where reranking & relevance filtering should prioritize matching events)
    vs a broad chronological timeline request (e.g. 'What did I do yesterday?').
    """
    if app_name and str(app_name).strip():
        return True

    sq = (search_query or "").strip().lower()
    if sq and sq not in _BROAD_ACTIVITY_QUERIES:
        if tokenize_for_rerank(sq, remove_stopwords=True):
            return True

    q_toks = tokenize_for_rerank(query or "", remove_stopwords=True)
    return len(q_toks) > 0


def _compute_bm25_scores(query_tokens: List[str], docs_tokens: List[List[str]]) -> List[float]:
    """Computes normalized BM25 scores in [0.0, 1.0] across candidate documents."""
    n_docs = len(docs_tokens)
    if n_docs == 0 or not query_tokens:
        return [0.0] * n_docs

    unique_q = list(dict.fromkeys(query_tokens))
    avg_dl = sum(len(d) for d in docs_tokens) / max(1, n_docs)
    avg_dl = max(avg_dl, 1.0)
    k1 = 1.5
    b = 0.75

    df: Dict[str, int] = {t: 0 for t in unique_q}
    for d in docs_tokens:
        d_set = set(d)
        for t in unique_q:
            if t in d_set:
                df[t] += 1

    idf: Dict[str, float] = {
        t: math.log((n_docs - df[t] + 0.5) / (df[t] + 0.5) + 1.0)
        for t in unique_q
    }

    raw_scores: List[float] = []
    for d in docs_tokens:
        dl = len(d)
        if dl == 0:
            raw_scores.append(0.0)
            continue
        tf_map: Dict[str, int] = {}
        for tok in d:
            tf_map[tok] = tf_map.get(tok, 0) + 1
        score = 0.0
        for qt in unique_q:
            tf = tf_map.get(qt, 0)
            if tf == 0:
                continue
            denom = tf + k1 * (1.0 - b + b * (dl / avg_dl))
            score += idf[qt] * ((tf * (k1 + 1.0)) / max(denom, 1e-9))
        raw_scores.append(score)

    max_s = max(raw_scores) if raw_scores else 0.0
    if max_s <= 0.0:
        return [0.0] * n_docs
    return [min(1.0, s / max_s) for s in raw_scores]


def _compute_exact_entity_bonus(query_text: str, query_tokens: List[str], doc_text: str) -> float:
    """Rewards exact phrase, filename, error name, and substring entity matches."""
    if not doc_text:
        return 0.0
    doc_low = doc_text.lower()
    q_low = (query_text or "").lower().strip()
    bonus = 0.0

    # Multi-word clean phrase match
    clean_terms = [t for t in query_tokens if "." not in t and "_" not in t]
    if len(clean_terms) >= 2:
        phrase = " ".join(clean_terms[:4])
        if phrase in doc_low:
            bonus += 0.25

    # Exact identifier / filename / error / numeric entity match
    identifiers = re.findall(r"[a-zA-Z0-9_.\-/]{3,}(?:\.[a-zA-Z0-9]{1,6}|error|exception)|\b\d{4,}\b", q_low)
    if identifiers:
        matched_ids = sum(1 for ident in identifiers if ident.lower() in doc_low)
        if matched_ids:
            bonus += min(0.35, 0.25 * matched_ids)

    # Substring coverage of rare query tokens (e.g. 'auth' matching 'authentication')
    if query_tokens:
        unique_q = list(dict.fromkeys(query_tokens))
        hits = sum(1 for qt in unique_q if qt in doc_low)
        coverage = hits / len(unique_q)
        bonus += 0.25 * coverage

    return min(1.0, bonus)


def app_matches_target(record_app: str, target_app: Optional[str]) -> float:
    """Returns 1.0 for exact/alias match, 0.7 for partial substring match, else 0.0."""
    if not target_app or not str(target_app).strip():
        return 0.0
    rec = (record_app or "").strip().lower()
    tgt = str(target_app).strip().lower()
    if not rec:
        return 0.0
    if rec == tgt:
        return 1.0
    aliases = APP_ALIASES.get(tgt, ())
    if rec in aliases or any(al in rec for al in aliases):
        return 1.0
    for canonical, al_list in APP_ALIASES.items():
        if tgt == canonical or tgt in al_list:
            if canonical in rec or any(al in rec for al in al_list):
                return 1.0
    if tgt in rec or rec in tgt:
        return 0.85
    return 0.0


def _compute_quality_score(text: str) -> float:
    """Scores activity summary informativeness in [0.0, 1.0]."""
    clean = (text or "").strip()
    low = clean.lower()
    if not clean or len(clean) < 12:
        return 0.1
    if any(p in low for p in _LOW_INFO_PHRASES):
        return 0.15
    # Longer, descriptive summaries with code/file/action details score higher
    length_score = min(1.0, len(clean) / 140.0)
    return 0.4 + 0.6 * length_score


def _sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-min(x, 60.0))
        return 1.0 / (1.0 + z)
    z = math.exp(max(x, -60.0))
    return z / (1.0 + z)


def rerank_activity_records(
    records: List[Dict[str, Any]],
    query: Optional[str] = None,
    search_query: Optional[str] = None,
    app_name: Optional[str] = None,
    top_k: Optional[int] = None,
    has_time_window: bool = False,
    preserve_chronological: bool = True,
    use_cross_encoder: bool = True,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Reranks decrypted user_activity records using hybrid multi-signal fusion:
      1. Dense cosine similarity (from Qdrant / Qwen3-Embedding-0.6B)
      2. BM25-IDF lexical + exact filename/error/phrase matching (solves encrypted payload blind spot)
      3. Application affinity matching (including VS Code / Chrome / Edge aliases)
      4. Summary informativeness / clarity + recency signal (for open-ended/status queries)
      5. Optional local CrossEncoder neural reranking when a model is cached locally
    """
    if not records:
        return [], {"reranked": False, "strategy": "none", "candidate_count": 0, "returned_count": 0}

    effective_query = (search_query or "").strip()
    if not effective_query or effective_query.lower() in _BROAD_ACTIVITY_QUERIES:
        effective_query = (query or "").strip()

    focused = is_focused_activity_query(query, search_query=search_query, app_name=app_name)
    is_recency_intent = any(
        k in (query or "").lower()
        for k in ("recent", "latest", "current", "now", "stage", "status", "project", "projects")
    )

    # Broad timeline query without topic/app focus: score quality only & preserve full timeline
    if not focused:
        scored: List[Dict[str, Any]] = []
        for rec in records:
            r_copy = dict(rec)
            q_score = _compute_quality_score(str(r_copy.get("summarized_text") or ""))
            r_copy["rerank_score"] = round(q_score, 4)
            r_copy["rerank_details"] = {"quality_score": round(q_score, 4)}
            scored.append(r_copy)
        if preserve_chronological:
            scored.sort(key=lambda x: x.get("timestamp", 0))
        if top_k is not None and not has_time_window:
            scored = scored[-top_k:] if is_recency_intent else scored[:top_k]
        return scored, {
            "reranked": True,
            "strategy": "timeline_quality",
            "focused": False,
            "candidate_count": len(records),
            "returned_count": len(scored),
            "top_rerank_score": max((r["rerank_score"] for r in scored), default=0.0),
        }

    # Focused query: compute hybrid signals
    query_tokens = tokenize_for_rerank(effective_query, remove_stopwords=True)
    if not query_tokens and app_name:
        query_tokens = tokenize_for_rerank(app_name, remove_stopwords=False)

    doc_texts = [
        f"{r.get('app_name', '')} {r.get('summarized_text', '')}"
        for r in records
    ]
    docs_tokens = [tokenize_for_rerank(t, remove_stopwords=True) for t in doc_texts]
    bm25_scores = _compute_bm25_scores(query_tokens, docs_tokens)

    # Normalize timestamps for recency signal
    timestamps = [int(r.get("timestamp") or 0) for r in records]
    min_ts = min(timestamps) if timestamps else 0
    max_ts = max(timestamps) if timestamps else 0
    ts_span = max(1, max_ts - min_ts)

    # Check if dense vector similarity actually varied across records (scroll fallback sets all to 1.0)
    raw_vec_scores = [float(r.get("score") or 0.0) for r in records]
    has_meaningful_vector_scores = len(set(round(s, 4) for s in raw_vec_scores)) > 1 or (
        len(raw_vec_scores) == 1 and raw_vec_scores[0] < 0.9999
    )

    preliminary: List[Dict[str, Any]] = []
    for idx, rec in enumerate(records):
        r_copy = dict(rec)
        raw_vec = float(r_copy.get("score") or 0.0)
        vec_score = max(0.0, min(1.0, raw_vec)) if has_meaningful_vector_scores else 0.0
        bm25 = bm25_scores[idx]
        exact_bonus = _compute_exact_entity_bonus(
            effective_query,
            query_tokens,
            doc_texts[idx],
        )
        lexical_score = min(1.0, 0.55 * bm25 + 0.45 * exact_bonus) if query_tokens else 0.0
        app_score = app_matches_target(str(r_copy.get("app_name") or ""), app_name)
        if app_score == 0.0 and query_tokens:
            # Also check if query mentions app name implicitly
            app_low = str(r_copy.get("app_name") or "").lower()
            for qt in query_tokens:
                if qt in app_low or app_matches_target(app_low, qt) > 0:
                    app_score = max(app_score, 0.8)
                    break

        quality_score = _compute_quality_score(str(r_copy.get("summarized_text") or ""))
        recency_score = ((int(r_copy.get("timestamp") or 0) - min_ts) / ts_span) if is_recency_intent else 0.5

        if has_meaningful_vector_scores and query_tokens:
            base_score = (
                0.38 * vec_score
                + 0.44 * lexical_score
                + 0.10 * app_score
                + 0.05 * quality_score
                + 0.03 * recency_score
            )
        elif query_tokens:
            base_score = (
                0.72 * lexical_score
                + 0.15 * app_score
                + 0.08 * quality_score
                + 0.05 * recency_score
            )
        else:
            # App-filter-only query (e.g. "Did I open Discord yesterday?")
            base_score = 0.65 * app_score + 0.25 * quality_score + 0.10 * recency_score

        r_copy["_base_rerank"] = base_score
        r_copy["rerank_details"] = {
            "vector_score": round(vec_score, 4),
            "lexical_score": round(lexical_score, 4),
            "bm25_score": round(bm25, 4),
            "exact_bonus": round(exact_bonus, 4),
            "app_score": round(app_score, 4),
            "quality_score": round(quality_score, 4),
            "recency_score": round(recency_score, 4),
        }
        preliminary.append(r_copy)

    preliminary.sort(key=lambda x: x["_base_rerank"], reverse=True)

    # Optional Cross-Encoder neural reranking on top candidates if locally cached
    ce_used = False
    ce_model = get_cached_cross_encoder() if use_cross_encoder else None
    if ce_model is not None and effective_query and preliminary:
        try:
            top_n = min(len(preliminary), 40)
            pairs = [
                (effective_query, f"[{p.get('app_name', 'App')}] {p.get('summarized_text', '')}")
                for p in preliminary[:top_n]
            ]
            raw_logits = ce_model.predict(pairs)
            for idx in range(top_n):
                ce_prob = _sigmoid(float(raw_logits[idx]))
                preliminary[idx]["rerank_details"]["cross_encoder_score"] = round(ce_prob, 4)
                preliminary[idx]["rerank_score"] = round(
                    0.50 * ce_prob + 0.50 * preliminary[idx]["_base_rerank"],
                    4,
                )
            for idx in range(top_n, len(preliminary)):
                preliminary[idx]["rerank_score"] = round(preliminary[idx]["_base_rerank"] * 0.5, 4)
            ce_used = True
        except Exception as e:
            logger.debug(f"[UserActivityReranker] CrossEncoder predict fallback: {e}")

    if not ce_used:
        for item in preliminary:
            item["rerank_score"] = round(item["_base_rerank"], 4)

    for item in preliminary:
        item.pop("_base_rerank", None)

    preliminary.sort(key=lambda x: x["rerank_score"], reverse=True)

    # Adaptive relevance filtering when strong signal exists
    max_score = preliminary[0]["rerank_score"] if preliminary else 0.0
    if query_tokens and max_score >= 0.42 and len(preliminary) > 5:
        min_keep = max(0.16, max_score * 0.35)
        filtered = [r for r in preliminary if r["rerank_score"] >= min_keep]
        if len(filtered) >= 3:
            preliminary = filtered

    if top_k is not None and top_k > 0:
        selected = preliminary[:top_k]
    else:
        selected = preliminary

    if preserve_chronological:
        selected = sorted(selected, key=lambda x: x.get("timestamp", 0))

    meta = {
        "reranked": True,
        "strategy": "hybrid_cross_encoder" if ce_used else "hybrid_bm25_dense",
        "cross_encoder_model": _CROSS_ENCODER_MODEL_USED if ce_used else None,
        "focused": True,
        "effective_query": effective_query,
        "candidate_count": len(records),
        "returned_count": len(selected),
        "top_rerank_score": round(max_score, 4),
    }
    return selected, meta
