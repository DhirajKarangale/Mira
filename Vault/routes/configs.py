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

class RedisConfigUpdateRequest(BaseModel):
    REDIS_HOST: Optional[str] = None
    REDIS_PORT: Optional[int] = Field(None, ge=1, le=65535)
    REDIS_DB: Optional[int] = Field(None, ge=0, le=15)
    REDIS_PASSWORD: Optional[str] = None
    REDIS_PROTOCOL: Optional[int] = Field(None, ge=2, le=3)
    REDIS_DECODE_RESPONSES: Optional[bool] = None
    SERVER_HOST: Optional[str] = None
    SERVER_RELOAD: Optional[bool] = None

@router.post('/config/message_broker', status_code=status.HTTP_200_OK)
async def update_message_broker_config(request: RedisConfigUpdateRequest):
    try:
        updates = request.model_dump(exclude_unset=True)
        if 'REDIS_PASSWORD' in updates and updates['REDIS_PASSWORD'] == '':
            updates['REDIS_PASSWORD'] = None
        if not updates:
            return config_storage.get_configuration('message_broker')
        return config_storage.update_configuration('message_broker', updates)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to update Redis configurations: {str(e)}'})
VALID_KB_RETENTIONS = ['Never auto delete', '5 years', '3 years', '1 year', '9 months', '6 months', '3 months']

class OperatorConfigUpdateRequest(BaseModel):
    CAPTURE_INTERVAL_SECS: Optional[int] = Field(None, ge=1, le=3600)
    AUTO_START: Optional[bool] = None
    mic_auto_start: Optional[bool] = None
    MIC_AUTO_START: Optional[bool] = None
    KNOWLEDGE_BASE_RETENTION_PERIOD: Optional[str] = None
    knowledge_base_retention_period: Optional[str] = None

@router.post('/config/operator', status_code=status.HTTP_200_OK)
async def update_operator_config(request: OperatorConfigUpdateRequest):
    try:
        updates = request.model_dump(exclude_unset=True)
        if 'knowledge_base_retention_period' in updates:
            val = updates.pop('knowledge_base_retention_period')
            if 'KNOWLEDGE_BASE_RETENTION_PERIOD' not in updates and val is not None:
                updates['KNOWLEDGE_BASE_RETENTION_PERIOD'] = val
        if 'MIC_AUTO_START' in updates:
            val = updates.pop('MIC_AUTO_START')
            if 'mic_auto_start' not in updates and val is not None:
                updates['mic_auto_start'] = val
        if 'KNOWLEDGE_BASE_RETENTION_PERIOD' in updates and updates['KNOWLEDGE_BASE_RETENTION_PERIOD'] is not None:
            retention_val = str(updates['KNOWLEDGE_BASE_RETENTION_PERIOD']).strip()
            matched = False
            for valid in VALID_KB_RETENTIONS:
                if retention_val.lower() == valid.lower():
                    updates['KNOWLEDGE_BASE_RETENTION_PERIOD'] = valid
                    matched = True
                    break
            if not matched:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={'message': f"Invalid Knowledge Base retention period '{retention_val}'. Must be one of: {', '.join(VALID_KB_RETENTIONS)}"})
        mic_val = updates.pop('mic_auto_start', None)
        if mic_val is not None:
            config_storage.update_voice_config({'mic_auto_start': mic_val})
        if not updates:
            resp = config_storage.get_configuration('operator')
        else:
            resp = config_storage.update_configuration('operator', updates)
        resp['mic_auto_start'] = config_storage.get_voice_config().get('mic_auto_start', False)
        return resp
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to update Operator configurations: {str(e)}'})


@router.get('/config/{key}', status_code=status.HTTP_200_OK)
async def get_config_by_path(key: str):
    try:
        return config_storage.get_configuration(key)
    except KeyError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={'message': str(e)})
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to retrieve configuration: {str(e)}'})

@router.post('/retention/cleanup', status_code=status.HTTP_200_OK)
async def trigger_cleanup():
    try:
        return log_manager.clean_expired_and_invalid_logs()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Cleanup failed: {str(e)}'})


@router.post('/services', status_code=status.HTTP_200_OK)
async def update_services_endpoint(services: Dict[str, str]):
    config.set_services(services)
    return {'status': 'success', 'services': config.get_services()}

@router.get('/services', status_code=status.HTTP_200_OK)
async def get_services_endpoint():
    return config.get_services()

