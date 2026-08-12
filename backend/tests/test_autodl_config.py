import pytest

from app.core.config import Settings
from app.core.production_checks import validate_production_settings


def test_settings_accept_autodl_modes() -> None:
    settings = Settings(
        rag_mode="real",
        vector_store_mode="qdrant",
        rerank_enabled=True,
        autodl_data_dir="/root/autodl-tmp/my-rag",
    )

    assert settings.rag_mode == "real"
    assert settings.vector_store_mode == "qdrant"
    assert settings.document_workers == 2
    assert settings.mineru_concurrency == 1
    assert settings.embedding_batch_size == 16
    assert "vector_store" not in Settings.model_fields

    assert settings.rerank_enabled is True
    assert settings.autodl_data_dir == "/root/autodl-tmp/my-rag"


def test_production_rejects_default_jwt_secret() -> None:
    settings = Settings(app_env="production", jwt_secret_key="change-me-in-local-env")

    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        validate_production_settings(settings)


def test_development_allows_mock_mode() -> None:
    settings = Settings(app_env="development", rag_mode="mock", vector_store_mode="memory")

    validate_production_settings(settings)


def test_production_rejects_mock_mode() -> None:
    settings = Settings(app_env="production", rag_mode="mock", jwt_secret_key="secure-production-secret")

    with pytest.raises(ValueError, match="RAG_MODE"):
        validate_production_settings(settings)



def test_production_rejects_memory_store_in_real_mode() -> None:
    settings = Settings(
        app_env="production",
        rag_mode="real",
        vector_store_mode="memory",
        jwt_secret_key="secure-production-secret",
    )

    with pytest.raises(ValueError, match="VECTOR_STORE_MODE"):
        validate_production_settings(settings)


def test_seed_demo_data_is_disabled_by_default() -> None:
    settings = Settings()

    assert settings.seed_demo_data is False


def test_production_requires_qwen_vl_key_when_enabled() -> None:
    settings = Settings(
        app_env="production",
        rag_mode="real",
        vector_store_mode="qdrant",
        jwt_secret_key="secure-production-secret",
        qwen_vl_enabled=True,
        dashscope_api_key="",
    )

    with pytest.raises(ValueError, match="DASHSCOPE_API_KEY"):
        validate_production_settings(settings)


def test_async_url_does_not_rewrite_existing_async_sqlite_url() -> None:
    from app.db.session import _async_url

    url = "sqlite+aiosqlite:///file:testdb?mode=memory&cache=shared&uri=true"

    assert _async_url(url) == url


def test_python_and_dev_port_examples_are_consistent() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    pyproject = (root / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    env_example = (root / ".env.example").read_text(encoding="utf-8")

    assert 'requires-python = ">=3.12"' in pyproject
    assert "BACKEND_PORT=8010" in env_example
    assert "FRONTEND_API_BASE_URL=http://localhost:8010/api/v1" in env_example
    assert "EMBEDDING_DIMENSION=1024" in env_example
    assert '"qdrant-client>=1.7.3,<1.8"' in pyproject

    assert '"ninja>=1.11"' in pyproject

def test_start_all_bootstraps_qdrant_and_waits_for_dependencies() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    script = (root / "start-all.sh").read_text(encoding="utf-8")

    assert "QDRANT_BIN" in script
    assert "/collections" in script
    assert "model_server.py embedding" in script
    assert "model_server.py reranker" in script
    assert "-m alembic upgrade head" in script
