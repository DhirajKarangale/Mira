from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional

from redis_client import get_redis_client
from vault_logger import log, log_error

from .timestamps import to_unix_timestamp


IMAGE_COMPARISON_RECENT_KEY = 'mira:image_comparison:recent'
IMAGE_COMPARISON_DATA_KEY_PREFIX = 'mira:image_comparison:data:'
IMAGE_COMPARISON_MAX_COUNT = 10

async def store_image_comparison_data(data: Dict[str, Any]) -> Dict[str, Any]:
    image_id = str(data.get('image_id') or uuid.uuid4())
    app_name = str(data.get('app_name', '')).strip()
    client = get_redis_client()
    record = {'image_id': image_id, 'app_name': app_name, 'timestamp': to_unix_timestamp(data.get('timestamp')), 'pixel_values': data.get('pixel_values'), 'grayscale_matrix': data.get('grayscale_matrix'), 'metadata': data.get('metadata') or {}}
    serialized = json.dumps(record)
    data_key = f'{IMAGE_COMPARISON_DATA_KEY_PREFIX}{image_id}'
    await client.set(data_key, serialized)
    await client.lrem(IMAGE_COMPARISON_RECENT_KEY, 0, image_id)
    await client.lpush(IMAGE_COMPARISON_RECENT_KEY, image_id)
    excess_ids = await client.lrange(IMAGE_COMPARISON_RECENT_KEY, IMAGE_COMPARISON_MAX_COUNT, -1)
    if excess_ids:
        for old_id in excess_ids:
            try:
                await client.delete(f'{IMAGE_COMPARISON_DATA_KEY_PREFIX}{old_id}')
            except Exception as e:
                log(f'Error purging expired image comparison data {old_id}: {e}')
        await client.ltrim(IMAGE_COMPARISON_RECENT_KEY, 0, IMAGE_COMPARISON_MAX_COUNT - 1)
    total_count = await client.llen(IMAGE_COMPARISON_RECENT_KEY)
    log(f"Stored image comparison data {image_id} for app '{app_name}' (recent count: {total_count})")
    return {'status': 'success', 'message': 'Image comparison data stored successfully', 'image_id': image_id, 'app_name': app_name, 'total_recent': total_count}

async def get_recent_image_comparison_data(limit: int=10) -> List[Dict[str, Any]]:
    client = get_redis_client()
    limit = min(max(int(limit), 1), IMAGE_COMPARISON_MAX_COUNT)
    image_ids = await client.lrange(IMAGE_COMPARISON_RECENT_KEY, 0, limit - 1)
    results: List[Dict[str, Any]] = []
    for img_id in image_ids:
        raw = await client.get(f'{IMAGE_COMPARISON_DATA_KEY_PREFIX}{img_id}')
        if raw:
            try:
                results.append(json.loads(raw))
            except Exception:
                pass
    return results

async def get_image_comparison_data_by_id(image_id: str) -> Optional[Dict[str, Any]]:
    client = get_redis_client()
    raw = await client.get(f'{IMAGE_COMPARISON_DATA_KEY_PREFIX}{image_id}')
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            return None
    return None

async def search_image_comparison_data(app_name: Optional[str]=None, limit: int=10) -> List[Dict[str, Any]]:
    client = get_redis_client()
    limit = min(max(int(limit), 1), IMAGE_COMPARISON_MAX_COUNT)
    image_ids = await client.lrange(IMAGE_COMPARISON_RECENT_KEY, 0, IMAGE_COMPARISON_MAX_COUNT - 1)
    normalized = app_name.strip().lower() if app_name else None
    results: List[Dict[str, Any]] = []
    for img_id in image_ids:
        raw = await client.get(f'{IMAGE_COMPARISON_DATA_KEY_PREFIX}{img_id}')
        if not raw:
            continue
        try:
            record = json.loads(raw)
            if normalized:
                rec_app = str(record.get('app_name', '')).strip().lower()
                if rec_app != normalized:
                    continue
            results.append(record)
            if len(results) >= limit:
                break
        except Exception:
            continue
    return results

async def remove_image_comparison_data(image_id: Optional[str]=None, app_name: Optional[str]=None, remove_all: bool=False) -> Dict[str, Any]:
    client = get_redis_client()
    if remove_all:
        recent_ids = await client.lrange(IMAGE_COMPARISON_RECENT_KEY, 0, -1)
        removed_count = 0
        for r_id in recent_ids:
            await client.delete(f'{IMAGE_COMPARISON_DATA_KEY_PREFIX}{r_id}')
            removed_count += 1
        await client.delete(IMAGE_COMPARISON_RECENT_KEY)
        try:
            extra_keys = await client.keys(f'{IMAGE_COMPARISON_DATA_KEY_PREFIX}*')
            for ek in extra_keys:
                await client.delete(ek)
        except Exception:
            pass
        log('Removed all image comparison data from Redis')
        return {'status': 'success', 'message': 'All image comparison data removed', 'removed_count': removed_count}
    if image_id:
        await client.lrem(IMAGE_COMPARISON_RECENT_KEY, 0, image_id)
        deleted = await client.delete(f'{IMAGE_COMPARISON_DATA_KEY_PREFIX}{image_id}')
        log(f'Removed image comparison data for {image_id}')
        return {'status': 'success', 'message': f'Image comparison data {image_id} removed', 'image_id': image_id, 'deleted': bool(deleted)}
    if app_name:
        records = await search_image_comparison_data(app_name=app_name, limit=IMAGE_COMPARISON_MAX_COUNT)
        removed_count = 0
        for rec in records:
            r_id = rec.get('image_id')
            if r_id:
                await client.lrem(IMAGE_COMPARISON_RECENT_KEY, 0, r_id)
                await client.delete(f'{IMAGE_COMPARISON_DATA_KEY_PREFIX}{r_id}')
                removed_count += 1
        log(f"Removed {removed_count} image comparison record(s) for app '{app_name}'")
        return {'status': 'success', 'message': f"Image comparison data for app '{app_name}' removed", 'app_name': app_name, 'removed_count': removed_count}
    return {'status': 'ignored', 'message': 'No image_id, app_name, or remove_all parameter specified', 'removed_count': 0}

