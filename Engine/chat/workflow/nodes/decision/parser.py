from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional


def _parse_decision_json(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    cleaned = re.sub(r'```(?:json)?', '', text).strip('` \n\r\t')
    try:
        return json.loads(cleaned)
    except Exception:
        # Extract outermost JSON object containing "route" when wrapped in extra text
        start = cleaned.find('{')
        end = cleaned.rfind('}')
        if start != -1 and end > start:
            try:
                candidate = json.loads(cleaned[start:end + 1])
                if isinstance(candidate, dict) and "route" in candidate:
                    return candidate
            except Exception:
                pass
        match = re.search(r'\{[^{}]*"route"[^{}]*\}', cleaned, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except Exception:
                pass
    return None

