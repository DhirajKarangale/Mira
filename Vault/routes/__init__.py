from __future__ import annotations

from fastapi import APIRouter

from .health import router as health_router
from .logs import router as logs_router
from .configs import router as configs_router
from .user import router as user_router
from .apps import router as apps_router
from .ai import router as ai_router
from .voice import router as voice_router
from .gnews import router as gnews_router
from .workers import router as workers_router
from .system import router as system_router
from .crypto import router as crypto_router
from .chats import router as chats_router
from .daily_suggestions import router as daily_suggestions_router

router = APIRouter(prefix='', tags=['Vault'])
router.include_router(health_router)
router.include_router(logs_router)
router.include_router(configs_router)
router.include_router(user_router)
router.include_router(apps_router)
router.include_router(ai_router)
router.include_router(voice_router)
router.include_router(gnews_router)
router.include_router(workers_router)
router.include_router(system_router)
router.include_router(crypto_router)
router.include_router(chats_router)
router.include_router(daily_suggestions_router)
