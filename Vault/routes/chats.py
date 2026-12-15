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

class ChatMessageCreateRequest(BaseModel):
    id: Optional[str] = None
    session_id: Optional[str] = None
    chat_name: Optional[str] = None
    role: str = Field(..., description="Role ('user' or 'ai')")
    content: str = Field(..., description="Message text content")
    created_at: Optional[str] = None

class ChatSessionItem(BaseModel):
    session_id: str
    chat_name: Optional[str] = None
    latest_created_at: str
    created_at: Optional[str] = None
    message_count: Optional[int] = 0

class ChatSessionsListResponse(BaseModel):
    sessions: List[ChatSessionItem]
    total_pages: int
    current_page: int
    total_items: int
    limit: int
    next_cursor: Optional[str] = None
    has_more: bool

class ChatMessageItem(BaseModel):
    id: str
    session_id: str
    chat_name: Optional[str] = None
    role: str
    content: str
    created_at: str

class ChatMessagesListResponse(BaseModel):
    session_id: str
    chat_name: Optional[str] = None
    messages: List[ChatMessageItem]
    total_pages: int
    current_page: int
    total_messages: int
    limit: int
    next_cursor: Optional[str] = None
    has_more: bool

class ChatSessionRenameRequest(BaseModel):
    chat_name: str = Field(..., min_length=1, max_length=100)


@router.get('/chats/sessions', response_model=ChatSessionsListResponse, status_code=status.HTTP_200_OK)
async def get_vault_chat_sessions(
    limit: int = Query(10, ge=1, le=100),
    offset: int = Query(0, ge=0),
    cursor: Optional[str] = Query(None),
    page: Optional[int] = Query(None, ge=1),
):
    try:
        result = config_storage.get_chat_sessions(
            limit=limit,
            offset=offset,
            cursor=cursor,
            page=page,
        )
        return result
    except Exception as e:
        logger.error(f'Failed to get chat sessions: {e}')
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={'message': f'Failed to retrieve chat sessions: {str(e)}'}
        )

@router.get('/chats/sessions/{session_id}', response_model=ChatMessagesListResponse, status_code=status.HTTP_200_OK)
async def get_vault_chats_by_session(
    session_id: str,
    limit: int = Query(30, ge=1, le=500),
    offset: int = Query(0, ge=0),
    cursor: Optional[str] = Query(None),
    page: Optional[int] = Query(None, ge=1),
):
    try:
        result = config_storage.get_chats_by_session(
            session_id=session_id,
            limit=limit,
            offset=offset,
            cursor=cursor,
            page=page,
        )
        return result
    except Exception as e:
        logger.error(f"Failed to get messages for session '{session_id}': {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={'message': f'Failed to retrieve chat messages: {str(e)}'}
        )

@router.post('/chats', response_model=ChatMessageItem, status_code=status.HTTP_201_CREATED)
async def create_vault_chat_message(request: ChatMessageCreateRequest):
    try:
        role = request.role.lower().strip()
        if role not in ('user', 'ai'):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={'message': "Role must be 'user' or 'ai'"}
            )
        saved = config_storage.save_chat_message(
            session_id=request.session_id or "",
            role=role,
            content=request.content,
            chat_name=request.chat_name,
            message_id=request.id,
            created_at=request.created_at,
        )
        return saved
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={'message': str(e)})
    except Exception as e:
        logger.error(f'Failed to save chat message: {e}')
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={'message': f'Failed to store chat message: {str(e)}'}
        )

@router.patch('/chats/sessions/{session_id}', status_code=status.HTTP_200_OK)
async def rename_vault_chat_session(session_id: str, request: ChatSessionRenameRequest):
    try:
        clean_sid = (session_id or "").strip()
        clean_name = (request.chat_name or "").strip()
        if not clean_name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={'message': 'chat_name cannot be empty'}
            )
        updated = config_storage.update_chat_session_name(clean_sid, clean_name)
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={'message': f"Chat session '{clean_sid}' not found."}
            )
        return {'status': 'success', 'session_id': clean_sid, 'chat_name': clean_name}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to rename session '{session_id}': {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={'message': f'Failed to update session name: {str(e)}'}
        )

@router.delete('/chats/all', status_code=status.HTTP_200_OK)
async def delete_all_vault_chats():
    try:
        deleted_count = config_storage.delete_all_chats()
        return {
            'status': 'success',
            'message': f"All chats deleted ({deleted_count} messages removed).",
            'deleted_count': deleted_count,
        }
    except Exception as e:
        logger.error(f"Failed to delete all chats: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={'message': f'Failed to delete all chats: {str(e)}'}
        )

@router.delete('/chats/sessions/{session_id}', status_code=status.HTTP_200_OK)
async def delete_vault_chat_session(session_id: str):
    try:
        config_storage.delete_chat_session(session_id)
        return {'status': 'success', 'message': f"Chat session '{session_id}' deleted."}
    except Exception as e:
        logger.error(f"Failed to delete chat session '{session_id}': {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={'message': f'Failed to delete chat session: {str(e)}'}
        )

@router.post('/chats/cleanup', status_code=status.HTTP_200_OK)
async def cleanup_vault_chats():
    try:
        deleted = config_storage.cleanup_duplicate_chats()
        return {'status': 'success', 'deleted': deleted}
    except Exception as e:
        logger.error(f"Failed to cleanup duplicate chats: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={'message': f'Failed to cleanup duplicate chats: {str(e)}'}
        )

