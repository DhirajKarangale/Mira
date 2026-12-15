from __future__ import annotations

from datetime import datetime
import logging
import os
import platform
from typing import Any, Dict, List, Optional, Union

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator

import config
import config_storage
import log_manager

logger = logging.getLogger("mira.vault.api")
router = APIRouter()

class UserDetailsRequest(BaseModel):
    user_name: Optional[str] = None
    email: Optional[str] = None
    phone_number: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None
    address: Optional[str] = None
    postal_code: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None

    @field_validator('latitude', 'longitude', mode='before')
    @classmethod
    def parse_coords(cls, v):
        if v == '' or v is None:
            return None
        try:
            return float(v)
        except (ValueError, TypeError):
            return None

@router.get('/user', status_code=status.HTTP_200_OK)
async def get_user_details():
    try:
        data = config_storage.get_configuration('user_details')
        has_data = any((v is not None and str(v).strip() != '' for v in data.values()))
        return {**data, 'exists': has_data}
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to retrieve user details: {str(e)}'})

@router.post('/user', status_code=status.HTTP_200_OK)
async def save_user_details(request: UserDetailsRequest):
    try:
        raw_updates = request.model_dump(exclude_unset=True)
        updates = {}
        for k, v in raw_updates.items():
            if isinstance(v, str):
                updates[k] = v.strip()
            elif v is not None or k in ('latitude', 'longitude'):
                updates[k] = v
        if not updates:
            data = config_storage.get_configuration('user_details')
            return {**data, 'exists': any((v is not None and str(v).strip() != '' for v in data.values()))}
        updated = config_storage.update_configuration('user_details', updates)
        # Notify Engine so User Knowledge Base updates immediately
        def _notify_engine(data_to_sync):
            try:
                import requests
                eng_url = config.get_service_url('engine')
                if eng_url:
                    requests.post(f"{eng_url.rstrip('/')}/user/profile", json=data_to_sync, timeout=1.5)
            except Exception:
                pass
        import threading
        threading.Thread(target=_notify_engine, args=(updated,), daemon=True).start()
        return {**updated, 'exists': True, 'message': 'User details saved successfully'}
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to save user details: {str(e)}'})

