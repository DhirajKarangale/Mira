from __future__ import annotations

import asyncio
import concurrent.futures
import logging
from pathlib import Path
import sys
from typing import Optional

logger = logging.getLogger("mira.engine.chat.mira_assistant.operations")

_CURRENT_DIR = Path(__file__).resolve().parent
REPO_ROOT = _CURRENT_DIR.parents[3]

for _p in (REPO_ROOT / "Engine", REPO_ROOT, REPO_ROOT / "Vault", REPO_ROOT / "Memory"):
    _p_str = str(_p)
    if _p_str not in sys.path:
        sys.path.insert(0, _p_str)


def _mask_key(key: Optional[str]) -> str:
    """Masks an API key for safe display (e.g. gsk_1234...abcd)."""
    if key is None:
        return "(not set)"
    k = str(key).strip()
    if not k or k.lower() in ("none", "(not set)"):
        return "(not set)"
    if len(k) <= 8:
        return "***"
    prefix_len = 6 if len(k) > 16 else 4
    suffix_len = 4 if len(k) > 16 else 2
    return f"{k[:prefix_len]}...{k[-suffix_len:]}"


def _run_coroutine_safely(coro):
    """Safely executes an async coroutine from synchronous code whether a loop is running or not."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
    else:
        return asyncio.run(coro)

