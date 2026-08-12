from app.core.config import Settings

_WEAK_VALUES = {
    "change-me-in-local-env",
    "root_password",
    "my_rag_password",
    "minioadmin",
    "replace-with-vllm-api-key-if-needed",
}


def validate_production_settings(settings: Settings) -> None:
    if settings.app_env != "production":
        return

    errors: list[str] = []
    if settings.jwt_secret_key in _WEAK_VALUES:
        errors.append("JWT_SECRET_KEY must be changed in production")
    if "my_rag_password" in settings.database_url or "root_password" in settings.database_url:
        errors.append("DATABASE_URL must not use default weak passwords in production")
    if settings.rag_mode == "mock":
        errors.append("RAG_MODE must not be mock in production")
    if settings.rag_mode == "real" and settings.vector_store_mode == "memory":
        errors.append("VECTOR_STORE_MODE must not be memory when RAG_MODE=real")
    if settings.qwen_vl_enabled and not settings.dashscope_api_key.strip():
        errors.append("DASHSCOPE_API_KEY is required when QWEN_VL_ENABLED=true")

    if errors:
        raise ValueError("; ".join(errors))
