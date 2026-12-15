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

class EngineWorkersConfig(BaseModel):
    chat_workers: int = Field(default=1, ge=1, le=50, description='Chat workers (1-50)')
    screenshot_extraction_workers: int = Field(default=1, ge=1, le=50, description='Screenshot extraction workers in memory (1-50)')
    screenshot_summarization_workers: int = Field(default=1, ge=1, le=50, description='Screenshot summarization workers in engine (1-50)')
    embedding_vector_store_workers: int = Field(default=1, ge=1, description='Embedding vector store workers in engine (>=1)')
    chat_workers_poll_time: float = Field(default=1.0, ge=0.1, le=1800.0, description='Poll time of chat worker (0.1-1800 sec)')
    screenshot_extraction_poll_time: float = Field(default=5.0, ge=1.0, le=1800.0, description='Poll time of screenshot extraction worker (1-1800 sec)')
    screenshot_summarization_poll_time: float = Field(default=5.0, ge=1.0, le=1800.0, description='Poll time of screenshot summarization (1-1800 sec)')
    embedding_vector_store_workers_poll_time: float = Field(default=1.0, gt=0.0, description='Poll time of embedding vector store workers in engine (>0 sec)')
    llm_workers: Optional[int] = Field(default=None, description='Backward compatibility alias for chat_workers')

class EngineWorkersUpdateRequest(BaseModel):
    chat_workers: Optional[int] = Field(default=None, ge=1, le=50)
    llm_workers: Optional[int] = Field(default=None, ge=1, le=50)
    screenshot_extraction_workers: Optional[int] = Field(default=None, ge=1, le=50)
    screenshot_summarization_workers: Optional[int] = Field(default=None, ge=1, le=50)
    embedding_vector_store_workers: Optional[int] = Field(default=None, ge=1)
    chat_workers_poll_time: Optional[float] = Field(default=None, ge=0.1, le=1800.0)
    llm_workers_poll_time: Optional[float] = Field(default=None, ge=0.1, le=1800.0)
    screenshot_extraction_poll_time: Optional[float] = Field(default=None, ge=1.0, le=1800.0)
    screenshot_summarization_poll_time: Optional[float] = Field(default=None, ge=1.0, le=1800.0)
    embedding_vector_store_workers_poll_time: Optional[float] = Field(default=None, gt=0.0)

@router.get('/engine/workers', response_model=EngineWorkersConfig, status_code=status.HTTP_200_OK)
async def get_engine_workers_endpoint():
    try:
        return config_storage.get_engine_workers()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to retrieve engine workers config: {str(e)}'})

@router.put('/engine/workers', response_model=EngineWorkersConfig, status_code=status.HTTP_200_OK)
async def update_engine_workers_endpoint(payload: Union[EngineWorkersUpdateRequest, Dict[str, Any]]):
    try:
        data = payload.model_dump(exclude_unset=True) if hasattr(payload, 'model_dump') else payload.dict(exclude_unset=True) if hasattr(payload, 'dict') else dict(payload)
        return config_storage.update_engine_workers(data)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={'message': str(e)})
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={'message': f'Failed to update engine workers config: {str(e)}'})

