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

class AIConfigResponse(BaseModel):
    id: Optional[int] = None
    llm_provider: str
    total_keys: int = 0
    current_key: int = 0
    keys: List[str] = []

class AIConfigUpdateRequest(BaseModel):
    llm_provider: Optional[str] = None
    keys: Optional[List[str]] = None
    add_keys: Optional[List[str]] = None
    remove_keys: Optional[List[str]] = None
    add_key: Optional[str] = None
    remove_key: Optional[str] = None
    current_key: Optional[int] = None
    total_keys: Optional[int] = None

@router.get('/ai/providers', response_model=List[str], status_code=status.HTTP_200_OK)
async def get_ai_providers():
    try:
        return config_storage.get_all_ai_providers()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to retrieve AI providers: {str(e)}'})

@router.get('/ai/configs', response_model=List[AIConfigResponse], status_code=status.HTTP_200_OK)
async def get_all_ai_configs():
    try:
        return config_storage.get_all_ai_configs()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to retrieve AI configs: {str(e)}'})

@router.get('/ai/configs/{provider}', response_model=AIConfigResponse, status_code=status.HTTP_200_OK)
async def get_ai_config_by_provider(provider: str):
    try:
        return config_storage.get_ai_config(provider)
    except KeyError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={'message': str(e)})
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={'message': str(e)})
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to retrieve AI config: {str(e)}'})

@router.post('/ai/configs/{provider}', response_model=AIConfigResponse, status_code=status.HTTP_200_OK)
async def update_ai_config_by_provider(provider: str, request: AIConfigUpdateRequest):
    try:
        add_keys = list(request.add_keys) if request.add_keys else []
        if request.add_key and request.add_key.strip():
            add_keys.append(request.add_key.strip())
        remove_keys = list(request.remove_keys) if request.remove_keys else []
        if request.remove_key and request.remove_key.strip():
            remove_keys.append(request.remove_key.strip())
        updated = config_storage.update_ai_config(provider=provider, keys=request.keys, add_keys=add_keys if add_keys else None, remove_keys=remove_keys if remove_keys else None, current_key=request.current_key, total_keys=request.total_keys)
        return updated
    except KeyError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={'message': str(e)})
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={'message': str(e)})
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to update AI config: {str(e)}'})

@router.delete('/ai/configs/{provider}', status_code=status.HTTP_200_OK)
async def delete_ai_config_endpoint(provider: str):
    try:
        return config_storage.delete_ai_config(provider)
    except KeyError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={'message': str(e)})
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to delete AI config: {str(e)}'})

class AIPrioritiesUpdateRequest(BaseModel):
    priorities: List[str]

@router.get('/ai/priorities', response_model=List[str], status_code=status.HTTP_200_OK)
async def get_ai_priorities_endpoint():
    try:
        return config_storage.get_ai_priorities()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to retrieve AI priorities: {str(e)}'})

@router.put('/ai/priorities', response_model=List[str], status_code=status.HTTP_200_OK)
async def update_ai_priorities_endpoint(payload: Union[List[str], AIPrioritiesUpdateRequest, Dict[str, Any]]):
    try:
        if isinstance(payload, list):
            items = payload
        elif hasattr(payload, 'priorities') and payload.priorities is not None:
            items = payload.priorities
        elif isinstance(payload, dict) and 'priorities' in payload:
            items = payload['priorities']
        else:
            raise ValueError("Expected a list of provider names or an object with 'priorities'.")
        return config_storage.update_ai_priorities(items)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={'message': str(e)})
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to update AI priorities: {str(e)}'})

@router.post('/config/sync-env', status_code=status.HTTP_200_OK)
async def sync_env_endpoint():
    try:
        return config_storage.sync_env_keys(force=True)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to synchronize environment keys: {str(e)}'})

