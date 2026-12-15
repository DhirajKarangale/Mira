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

class GNewsConfigResponse(BaseModel):
    id: str
    total_keys: int = 0
    current_key: int = 0
    keys: List[str] = []

class GNewsConfigUpdateRequest(BaseModel):
    keys: Optional[List[str]] = None
    add_keys: Optional[List[str]] = None
    remove_keys: Optional[List[str]] = None
    add_key: Optional[str] = None
    remove_key: Optional[str] = None
    current_key: Optional[int] = None

@router.get('/news/config', response_model=GNewsConfigResponse, status_code=status.HTTP_200_OK)
async def get_gnews_config_endpoint():
    try:
        return config_storage.get_gnews_config()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to retrieve GNews configuration: {str(e)}'})

@router.post('/news/config', response_model=GNewsConfigResponse, status_code=status.HTTP_200_OK)
async def update_gnews_config_endpoint(request: GNewsConfigUpdateRequest):
    try:
        add_keys = list(request.add_keys) if request.add_keys else []
        if request.add_key and request.add_key.strip():
            add_keys.append(request.add_key.strip())
        remove_keys = list(request.remove_keys) if request.remove_keys else []
        if request.remove_key and request.remove_key.strip():
            remove_keys.append(request.remove_key.strip())
        return config_storage.update_gnews_config(
            keys=request.keys,
            add_keys=add_keys if add_keys else None,
            remove_keys=remove_keys if remove_keys else None,
            current_key=request.current_key
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={'message': str(e)})
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to update GNews configuration: {str(e)}'})

@router.delete('/news/config', status_code=status.HTTP_200_OK)
async def delete_gnews_config_endpoint():
    try:
        return config_storage.delete_gnews_config()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to delete GNews configuration: {str(e)}'})

