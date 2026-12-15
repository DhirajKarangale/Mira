from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Union


def to_unix_timestamp(ts: Any) -> Union[int, float]:
    if ts is None:
        return int(datetime.now(timezone.utc).timestamp())
    if isinstance(ts, (int, float)):
        return ts
    if isinstance(ts, str):
        s = ts.strip()
        try:
            val = float(s)
            return int(val) if val.is_integer() else val
        except ValueError:
            pass
        for fmt in ('%d/%m/%YT%H:%M:%S', '%d/%m/%Y %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S', '%d-%m-%YT%H-%M-%S', '%d-%m-%Y %H:%M:%S'):
            try:
                dt = datetime.strptime(s, fmt)
                return int(dt.astimezone().timestamp())
            except ValueError:
                pass
        try:
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.astimezone()
            return int(dt.timestamp())
        except Exception:
            pass
    return int(datetime.now(timezone.utc).timestamp())

