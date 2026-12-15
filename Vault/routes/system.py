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

class SystemStorageResponse(BaseModel):
    system_storage_path: str
    knowledge_base_path: str
    logs_path: str

@router.get('/system/storage', response_model=SystemStorageResponse, status_code=status.HTTP_200_OK)
async def get_system_storage_endpoint():
    try:
        sys_path = str(config.SYSTEM_DIR.resolve())
        kb_path = str((config.SYSTEM_DIR / 'knowledge_base').resolve())
        logs_path = str(config.LOGS_DIR.resolve())
        return {'system_storage_path': sys_path, 'knowledge_base_path': kb_path, 'logs_path': logs_path}
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to retrieve system storage path: {str(e)}'})

