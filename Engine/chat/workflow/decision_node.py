from __future__ import annotations

"""Compatibility facade for the modularized decision node package."""

from .nodes.decision import (
    ACTIVE_ROUTE_TARGETS,
    AVAILABLE_ROUTES,
    _fast_route_heuristic,
    _heuristic_fallback,
    _infer_detail_level,
    _is_pure_conversational,
    _parse_decision_json,
    decision_node,
)

__all__ = [
    "AVAILABLE_ROUTES",
    "ACTIVE_ROUTE_TARGETS",
    "decision_node",
    "_fast_route_heuristic",
    "_infer_detail_level",
    "_is_pure_conversational",
    "_parse_decision_json",
    "_heuristic_fallback",
]
