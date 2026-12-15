from __future__ import annotations

"""Compatibility facade for the modularized user_activity node package."""

from .nodes.user_activity import (
    COLLECTION_NAME,
    KB_NAME_PATTERN,
    _build_session_blocks,
    _clean_caption_summary,
    _decrypt_text,
    _find_relevant_knowledge_bases,
    _formulate_activity_response,
    _get_kb_base_dir,
    _query_single_kb,
    _search_across_knowledge_bases,
    _understand_activity_query,
    user_activity_node,
)

__all__ = [
    "COLLECTION_NAME",
    "KB_NAME_PATTERN",
    "user_activity_node",
    "_clean_caption_summary",
    "_build_session_blocks",
    "_formulate_activity_response",
    "_understand_activity_query",
    "_get_kb_base_dir",
    "_find_relevant_knowledge_bases",
    "_decrypt_text",
    "_query_single_kb",
    "_search_across_knowledge_bases",
]
