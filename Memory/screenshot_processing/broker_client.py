from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict, List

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


def get_broker_base_url() -> str:
    mb_url = config.get_service_url('message_broker') or config.MESSAGE_BROKER_URL
    if not mb_url:
        raise RuntimeError('Message Broker URL is not configured')
    return mb_url.rstrip('/')


def poll_broker_jobs(consumer_key: str, count: int=1) -> List[Dict[str, Any]]:
    base_url = get_broker_base_url()
    endpoint = f'{base_url}/jobs'
    params = {'consumer_key': consumer_key, 'count': count}
    try:
        resp = requests.get(endpoint, params=params, timeout=5.0)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        log(f"Polling '{consumer_key}' from Message Broker failed: {e}")
        return []

def remove_broker_job(consumer_key: str, job_id: str) -> bool:
    base_url = get_broker_base_url()
    endpoint = f'{base_url}/jobs'
    params = {'consumer_key': consumer_key, 'job_id': job_id}
    try:
        resp = requests.delete(endpoint, params=params, timeout=5.0)
        return resp.status_code == 200
    except Exception as e:
        log(f'Failed to remove job {job_id} from {consumer_key}: {e}')
        return False

def publish_broker_job(job_payload: Dict[str, Any]) -> bool:
    base_url = get_broker_base_url()
    endpoint = f'{base_url}/jobs'
    try:
        resp = requests.post(endpoint, json=job_payload, timeout=5.0)
        resp.raise_for_status()
        return True
    except Exception as e:
        log(f'Failed to publish job to Message Broker: {e}')
        return False

