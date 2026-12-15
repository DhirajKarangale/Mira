from __future__ import annotations

"""Compatibility facade aggregating modular Vault domain routers."""

from routes.ai import *  # noqa: F401,F403
from routes.apps import *  # noqa: F401,F403
from routes.chats import *  # noqa: F401,F403
from routes.configs import *  # noqa: F401,F403
from routes.crypto import *  # noqa: F401,F403
from routes.daily_suggestions import *  # noqa: F401,F403
from routes.gnews import *  # noqa: F401,F403
from routes.health import *  # noqa: F401,F403
from routes.logs import *  # noqa: F401,F403
from routes.system import *  # noqa: F401,F403
from routes.user import *  # noqa: F401,F403
from routes.voice import *  # noqa: F401,F403
from routes.workers import *  # noqa: F401,F403

# Import aggregated root router LAST so wildcard re-exports cannot shadow it
from routes import router  # noqa: F401
