from __future__ import annotations

from pathlib import Path
import sys
from typing import Optional

import requests

_memory_dir = Path(__file__).resolve().parent.parent
if str(_memory_dir) not in sys.path:
    sys.path.insert(0, str(_memory_dir))
try:
    import config
    from vault_logger import log
except ImportError:
    from Memory import config
    from Memory.vault_logger import log


def get_operator_base_url() -> Optional[str]:
    op_url = config.get_service_url('operator') or config.OPERATOR_URL
    return op_url.rstrip('/') if op_url else None

def call_operator_delete_screenshot(image_path: str) -> bool:
    operator_url = get_operator_base_url()
    if operator_url:
        endpoint = f'{operator_url}/delete'
        try:
            resp = requests.post(endpoint, json={'image_path': str(image_path)}, timeout=4.0)
            if resp.status_code in (200, 404):
                return True
        except Exception as e:
            log(f'Operator delete screenshot API call failed ({e}), attempting local removal')
    try:
        p = Path(image_path)
        if p.exists():
            p.unlink(missing_ok=True)
            return True
    except Exception as e:
        log(f"Fallback deletion failed for '{image_path}': {e}")
    return False

