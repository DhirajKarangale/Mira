from __future__ import annotations

"""Compatibility facade for the modularized Vault storage package."""

if __package__:
    from .storage import db as _db, env_sync as _env_sync
    from .storage.ai_configs import (
        _seed_default_ai_configs,
        delete_ai_config,
        get_ai_config,
        get_ai_priorities,
        get_all_ai_configs,
        get_all_ai_providers,
        update_ai_config,
        update_ai_priorities,
    )
    from .storage.app_permissions import (
        get_all_app_permissions,
        refresh_app_permissions,
        update_app_permission,
    )
    from .storage.chats import (
        _decode_cursor,
        _encode_cursor,
        delete_all_chats,
        delete_chat_session,
        get_chat_session_name,
        get_chat_sessions,
        get_chats_by_session,
        save_chat_message,
        update_chat_session_name,
    )
    from .storage.daily_suggestions import (
        _format_daily_suggestion_row,
        find_daily_suggestions_entry_for_today,
        format_completed_column,
        get_daily_suggestions_history,
        get_latest_daily_suggestions,
        get_previous_daily_suggestions,
        parse_completed_column,
        save_daily_suggestions,
        update_suggestion_completion,
    )
    from .storage.db import (
        INDEX_REGEX,
        TABLE_REGEX,
        cleanup_duplicate_chats,
        get_db_conn,
        get_encrypted_db_path,
        get_parsed_schema,
        get_schema_file_path,
        init_config_storage,
        parse_schema_file,
        save_config_storage,
    )
    from .storage.env_sync import (
        PROVIDER_ENV_PATTERNS,
        _parse_keys_from_value,
        get_candidate_env_paths,
        match_provider_for_env,
        parse_env_file,
        sync_env_keys,
    )
    from .storage.gnews import (
        _seed_default_gnews_config,
        delete_gnews_config,
        get_gnews_config,
        update_gnews_config,
    )
    from .storage.settings import get_configuration, update_configuration
    from .storage.voice_configs import (
        _seed_default_voice_models,
        delete_voice_model,
        get_all_voice_models,
        get_all_voice_providers,
        get_voice_config,
        get_voice_keys,
        get_voice_model,
        update_voice_config,
        update_voice_current_key,
        update_voice_model,
    )
    from .storage.workers import get_engine_workers, update_engine_workers
else:
    from storage import db as _db, env_sync as _env_sync
    from storage.ai_configs import (
        _seed_default_ai_configs,
        delete_ai_config,
        get_ai_config,
        get_ai_priorities,
        get_all_ai_configs,
        get_all_ai_providers,
        update_ai_config,
        update_ai_priorities,
    )
    from storage.app_permissions import (
        get_all_app_permissions,
        refresh_app_permissions,
        update_app_permission,
    )
    from storage.chats import (
        _decode_cursor,
        _encode_cursor,
        delete_all_chats,
        delete_chat_session,
        get_chat_session_name,
        get_chat_sessions,
        get_chats_by_session,
        save_chat_message,
        update_chat_session_name,
    )
    from storage.daily_suggestions import (
        _format_daily_suggestion_row,
        find_daily_suggestions_entry_for_today,
        format_completed_column,
        get_daily_suggestions_history,
        get_latest_daily_suggestions,
        get_previous_daily_suggestions,
        parse_completed_column,
        save_daily_suggestions,
        update_suggestion_completion,
    )
    from storage.db import (
        INDEX_REGEX,
        TABLE_REGEX,
        cleanup_duplicate_chats,
        get_db_conn,
        get_encrypted_db_path,
        get_parsed_schema,
        get_schema_file_path,
        init_config_storage,
        parse_schema_file,
        save_config_storage,
    )
    from storage.env_sync import (
        PROVIDER_ENV_PATTERNS,
        _parse_keys_from_value,
        get_candidate_env_paths,
        match_provider_for_env,
        parse_env_file,
        sync_env_keys,
    )
    from storage.gnews import (
        _seed_default_gnews_config,
        delete_gnews_config,
        get_gnews_config,
        update_gnews_config,
    )
    from storage.settings import get_configuration, update_configuration
    from storage.voice_configs import (
        _seed_default_voice_models,
        delete_voice_model,
        get_all_voice_models,
        get_all_voice_providers,
        get_voice_config,
        get_voice_keys,
        get_voice_model,
        update_voice_config,
        update_voice_current_key,
        update_voice_model,
    )
    from storage.workers import get_engine_workers, update_engine_workers


def __getattr__(name: str):
    if name in ("_DB_CONN", "_PARSED_SCHEMA"):
        return getattr(_db, name)
    if name == "_LAST_ENV_STATE":
        return getattr(_env_sync, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
