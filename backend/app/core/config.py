from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Always read .env from the project root, no matter where the process is started from.
# This prevents the "two .env files drifting apart" bug.
_ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
_ENV_FILE = _ROOT_DIR / ".env"


class Settings(BaseSettings):
    app_env: str = "development"
    app_name: str = "my-rag"
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:5173"

    database_url: str = "sqlite:///./test.db"
    redis_url: str = "redis://localhost:6379/0"

    rag_mode: Literal["mock", "real"] = "mock"
    vector_store_mode: Literal["memory", "qdrant"] = "qdrant"
    rerank_enabled: bool = False
    seed_demo_data: bool = False
    autodl_data_dir: str = "/root/autodl-tmp/my-rag"

    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "rag_chunks_v4_plus"
    embedding_dimension: int = Field(default=1024, ge=1)
    milvus_host: str = "localhost"
    milvus_port: int = 19530
    milvus_collection: str = "rag_chunks"

    jwt_secret_key: str = Field(default="change-me-in-local-env", min_length=8)
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 1440

    file_storage_dir: str = str(_ROOT_DIR / "storage" / "files")
    parsed_storage_dir: str = str(_ROOT_DIR / "storage" / "parsed")
    max_upload_mb: int = 100

    mineru_api_base_url: str = "https://api.mineru.example.com"
    mineru_api_key: str = ""
    mineru_timeout_seconds: int = 120
    pdf_glyph_recovery_font_dir: str = str(_ROOT_DIR.parent / "models" / "fonts")

    qwen_vl_enabled: bool = False
    dashscope_api_key: str = ""
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    qwen_vl_model: str = "qwen3-vl-flash"
    qwen_vl_review_mode: Literal["auto", "all"] = "auto"
    qwen_vl_fail_open: bool = True
    qwen_vl_enable_thinking: bool = True
    qwen_vl_timeout_seconds: float = Field(default=120, ge=1, le=600)
    qwen_vl_concurrency: int = Field(default=2, ge=1, le=8)
    qwen_vl_max_pages: int = Field(default=12, ge=1, le=100)
    qwen_vl_max_mineru_images: int = Field(default=24, ge=0, le=200)
    qwen_vl_render_dpi: int = Field(default=144, ge=72, le=240)
    qwen_vl_min_text_chars: int = Field(default=80, ge=0, le=5000)
    qwen_vl_min_image_area_ratio: float = Field(default=0.15, ge=0, le=1)
    qwen_vl_min_drawing_count: int = Field(default=20, ge=0, le=10000)
    qwen_vl_min_image_width: int = Field(default=32, ge=1, le=4096)
    qwen_vl_min_image_height: int = Field(default=32, ge=1, le=4096)
    qwen_vl_dark_pixel_threshold: int = Field(default=10, ge=0, le=254)
    qwen_vl_max_dark_pixel_ratio: float = Field(default=0.90, ge=0, le=1)
    qwen_vl_max_text_chars: int = Field(default=12000, ge=100, le=100000)
    qwen_vl_max_output_tokens: int = Field(default=2048, ge=128, le=8192)

    vllm_embedding_base_url: str = "http://0.0.0.0:8001"
    vllm_embedding_model: str = "bge-m3"
    vllm_reranker_base_url: str = "http://0.0.0.0:8002"
    vllm_reranker_model: str = "bge-reranker-base"
    vllm_llm_base_url: str = "http://0.0.0.0:8000"
    vllm_llm_model: str = "qwen2.5-7B"
    vllm_api_key: str = ""

    # V4+ structured parent-child chunking settings.
    chunk_size: int = 800
    chunk_overlap: int = 100
    chunk_strategy: str = "v4_plus"
    chunk_tokenizer_path: str = str(
        _ROOT_DIR.parent / "models" / "bge-m3" / "tokenizer.json"
    )
    parent_chunk_min_tokens: int = Field(default=400, ge=1)
    parent_chunk_target_tokens: int = Field(default=1000, ge=1)
    parent_chunk_max_tokens: int = Field(default=1400, ge=1)
    child_chunk_min_tokens: int = Field(default=120, ge=1)
    child_chunk_target_tokens: int = Field(default=260, ge=1)
    child_chunk_max_tokens: int = Field(default=380, ge=1)
    child_chunk_overlap_tokens: int = Field(default=40, ge=0)
    semantic_unit_target_tokens: int = Field(default=72, ge=1, le=256)
    semantic_unit_max_tokens: int = Field(default=96, ge=1, le=384)
    semantic_max_units: int = Field(default=2048, ge=1, le=8192)
    semantic_embedding_batch_units: int = Field(default=256, ge=1, le=2048)
    semantic_similarity_threshold: float = Field(default=0.72, ge=-1.0, le=1.0)
    retrieval_top_k: int = 40
    rerank_top_k: int = 3
    # V4+ is the only runtime retrieval path: hybrid recall with query rewriting.
    hybrid_keyword_top_k: int = Field(default=60, ge=1, le=500)
    hybrid_rrf_k: int = Field(default=60, ge=1, le=1000)
    hybrid_semantic_weight: float = Field(default=1.5, ge=0.0, le=10.0)
    hybrid_keyword_weight: float = Field(default=0.5, ge=0.0, le=10.0)
    hybrid_keyword_scan_limit: int = Field(default=5000, ge=100, le=100000)
    query_rewrite_timeout_seconds: float = Field(default=12.0, ge=1.0, le=120.0)
    query_rewrite_cache_size: int = Field(default=512, ge=0, le=10000)

    document_workers: int = Field(default=2, ge=1, le=8)
    mineru_concurrency: int = Field(default=1, ge=1, le=4)
    embedding_concurrency: int = Field(default=1, ge=1, le=8)
    embedding_batch_size: int = Field(default=16, ge=1, le=128)
    rerank_concurrency: int = Field(default=2, ge=1, le=8)
    llm_request_concurrency: int = Field(default=4, ge=1, le=32)
    document_job_max_attempts: int = Field(default=3, ge=1, le=10)

    model_config = SettingsConfigDict(env_file=_ENV_FILE, env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
