import os
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, NonNegativeInt, PositiveInt, SecretStr

PROJECT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE = PROJECT_DIR / ".salespilot" / "demo.sqlite3"
DEFAULT_MODELS_DIR = PROJECT_DIR / ".salespilot" / "models"
DEFAULT_WEB_ORIGINS = ("http://127.0.0.1:4173", "http://localhost:4173")


def load_dotenv_defaults(env_file: Path | None = None) -> dict[str, str]:
    """解析项目 .env 键值对作为环境变量缺省来源，不修改进程 os.environ。"""
    target = PROJECT_DIR / ".env" if env_file is None else Path(env_file)
    if not target.is_file():
        return {}
    values: dict[str, str] = {}
    for raw_line in target.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, raw_value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key] = value
    return values


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    profile: Literal["demo", "enterprise"] = "demo"
    model_provider: Literal["fixture"] = "fixture"
    database_path: Path = DEFAULT_DATABASE
    web_origins: tuple[str, ...] = DEFAULT_WEB_ORIGINS
    secure_cookie: bool = False
    session_seconds: PositiveInt = 8 * 60 * 60
    demo_password_a: SecretStr | None = None
    demo_password_b: SecretStr | None = None
    docling_artifacts: Path | None = None
    rag_mode: Literal["disabled", "demo", "local"] = "disabled"
    rag_store_backend: Literal["sqlite", "postgres", "qdrant"] = "sqlite"
    postgres_dsn: SecretStr | None = None
    qdrant_url: str | None = None
    qdrant_api_key: SecretStr | None = None
    qdrant_path: Path | None = None
    qdrant_collection_prefix: str = "salespilot_chunks"
    redis_url: SecretStr | None = None
    oidc_issuer: str | None = None
    oidc_audience: str | None = None
    oidc_jwks_url: str | None = None
    oidc_default_org: str | None = None
    oidc_org_claim: str = "org_id"
    rag_index_path: Path | None = None
    rag_embedding_model_id: str = "workspace-default"
    rag_models_dir: Path = DEFAULT_MODELS_DIR
    rag_embedding_device: Literal["cpu", "cuda"] = "cpu"
    rag_rebuild_background: bool = True
    object_store_backend: Literal["local", "s3"] = "local"
    object_store_dir: Path | None = None
    s3_endpoint_url: str | None = None
    s3_bucket: str | None = None
    s3_region: str | None = None
    s3_prefix: str = "objects/"
    s3_access_key: str | None = None
    s3_secret_key: SecretStr | None = None
    model_config_key: SecretStr | None = None
    model_allowed_base_urls: tuple[str, ...] = ()
    mcp_gateway_mode: Literal["auto", "embedded", "context_forge"] = "auto"
    mcp_gateway_url: str | None = None
    mcp_gateway_token: SecretStr | None = None
    mcp_allowed_hosts: tuple[str, ...] = ()
    login_window_seconds: PositiveInt = 300
    login_sales_max_attempts: PositiveInt = 5
    login_sales_lock_seconds: PositiveInt = 300
    login_admin_max_attempts: PositiveInt = 3
    login_admin_lock_seconds: PositiveInt = 900
    login_ip_max_attempts: PositiveInt = 20
    login_ip_lock_seconds: PositiveInt = 600
    login_captcha_threshold: NonNegativeInt = 2
    login_ip_captcha_threshold: NonNegativeInt = 6
    login_captcha_ttl_seconds: PositiveInt = 180
    trust_proxy_headers: bool = False

    @classmethod
    def from_environment(cls, env_file: Path | None = None) -> Self:
        dotenv = load_dotenv_defaults(env_file)

        def get_env(name: str, default: str | None = None) -> str | None:
            if name in os.environ:
                return os.environ[name]
            if name in dotenv:
                return dotenv[name]
            return default

        database_path_str = get_env("SALESPILOT_DB_PATH") or str(DEFAULT_DATABASE)
        object_dir = get_env("SALESPILOT_OBJECT_STORE_DIR") or None
        raw_model_key = (get_env("SALESPILOT_MODEL_CONFIG_KEY") or "").strip()
        if not raw_model_key or raw_model_key == "REPLACE_WITH_FERNET_KEY":
            key_candidates = [Path(database_path_str).expanduser().resolve().parent / "dev-model.key"]
            if env_file is None:
                key_candidates.append(PROJECT_DIR / ".salespilot" / "dev-model.key")
            else:
                key_candidates.append(Path(env_file).resolve().parent / ".salespilot" / "dev-model.key")
            raw_model_key = ""
            for candidate in key_candidates:
                if candidate.is_file():
                    text = candidate.read_text(encoding="utf-8").strip()
                    if text:
                        raw_model_key = text
                        break

        return cls(
            profile=get_env("SALESPILOT_PROFILE", "demo"),
            model_provider=get_env("SALESPILOT_MODEL_PROVIDER", "fixture"),
            database_path=database_path_str,
            web_origins=tuple(
                origin.strip()
                for origin in (get_env(
                    "SALESPILOT_WEB_ORIGINS", ",".join(DEFAULT_WEB_ORIGINS)
                ) or "").split(",")
                if origin.strip()
            ),
            secure_cookie=get_env("SALESPILOT_SECURE_COOKIE", "false"),
            demo_password_a=get_env("SALESPILOT_DEMO_PASSWORD_A") or None,
            demo_password_b=get_env("SALESPILOT_DEMO_PASSWORD_B") or None,
            docling_artifacts=get_env("SALESPILOT_DOCLING_ARTIFACTS") or None,
            rag_mode=get_env("SALESPILOT_RAG_MODE", "disabled"),
            rag_store_backend=get_env("SALESPILOT_RAG_STORE_BACKEND", "sqlite"),
            postgres_dsn=get_env("SALESPILOT_POSTGRES_DSN") or None,
            qdrant_url=get_env("SALESPILOT_QDRANT_URL") or None,
            qdrant_api_key=get_env("SALESPILOT_QDRANT_API_KEY") or None,
            qdrant_path=Path(get_env("SALESPILOT_QDRANT_PATH")) if get_env("SALESPILOT_QDRANT_PATH") else None,
            qdrant_collection_prefix=get_env("SALESPILOT_QDRANT_COLLECTION_PREFIX", "salespilot_chunks"),
            redis_url=get_env("SALESPILOT_REDIS_URL") or None,
            oidc_issuer=get_env("SALESPILOT_OIDC_ISSUER") or None,
            oidc_audience=get_env("SALESPILOT_OIDC_AUDIENCE") or None,
            oidc_jwks_url=get_env("SALESPILOT_OIDC_JWKS_URL") or None,
            oidc_default_org=get_env("SALESPILOT_OIDC_DEFAULT_ORG") or None,
            oidc_org_claim=get_env("SALESPILOT_OIDC_ORG_CLAIM", "org_id"),
            rag_index_path=get_env("SALESPILOT_RAG_INDEX_PATH") or None,
            rag_embedding_model_id=get_env("SALESPILOT_RAG_EMBEDDING_MODEL_ID", "workspace-default"),
            rag_models_dir=Path(get_env("SALESPILOT_RAG_MODELS_DIR") or str(DEFAULT_MODELS_DIR)),
            rag_embedding_device=get_env("SALESPILOT_RAG_EMBEDDING_DEVICE", "cpu"),
            rag_rebuild_background=(get_env("SALESPILOT_RAG_REBUILD_BACKGROUND", "true") or "true").lower() not in {"0", "false", "no"},
            object_store_backend=get_env("SALESPILOT_OBJECT_STORE_BACKEND", "local"),
            object_store_dir=Path(object_dir) if object_dir else None,
            s3_endpoint_url=get_env("SALESPILOT_S3_ENDPOINT_URL") or None,
            s3_bucket=get_env("SALESPILOT_S3_BUCKET") or None,
            s3_region=get_env("SALESPILOT_S3_REGION") or None,
            s3_prefix=get_env("SALESPILOT_S3_PREFIX", "objects/"),
            s3_access_key=get_env("SALESPILOT_S3_ACCESS_KEY") or None,
            s3_secret_key=get_env("SALESPILOT_S3_SECRET_KEY") or None,
            model_config_key=raw_model_key or None,
            model_allowed_base_urls=tuple(
                url.strip() for url in (get_env("SALESPILOT_MODEL_ALLOWED_BASE_URLS", "") or "").split(",")
                if url.strip()
            ),
            mcp_gateway_mode=(get_env("SALESPILOT_MCP_GATEWAY_MODE", "auto") or "auto").strip().lower() or "auto",
            mcp_gateway_url=get_env("SALESPILOT_MCP_GATEWAY_URL") or None,
            mcp_gateway_token=get_env("SALESPILOT_MCP_GATEWAY_TOKEN") or None,
            mcp_allowed_hosts=tuple(
                host.strip().lower() for host in (get_env("SALESPILOT_MCP_ALLOWED_HOSTS", "") or "").split(",")
                if host.strip()
            ),
            login_window_seconds=int(get_env("SALESPILOT_LOGIN_WINDOW_SECONDS", "300") or "300"),
            login_sales_max_attempts=int(get_env("SALESPILOT_LOGIN_SALES_MAX_ATTEMPTS", "5") or "5"),
            login_sales_lock_seconds=int(get_env("SALESPILOT_LOGIN_SALES_LOCK_SECONDS", "300") or "300"),
            login_admin_max_attempts=int(get_env("SALESPILOT_LOGIN_ADMIN_MAX_ATTEMPTS", "3") or "3"),
            login_admin_lock_seconds=int(get_env("SALESPILOT_LOGIN_ADMIN_LOCK_SECONDS", "900") or "900"),
            login_ip_max_attempts=int(get_env("SALESPILOT_LOGIN_IP_MAX_ATTEMPTS", "20") or "20"),
            login_ip_lock_seconds=int(get_env("SALESPILOT_LOGIN_IP_LOCK_SECONDS", "600") or "600"),
            login_captcha_threshold=int(get_env("SALESPILOT_LOGIN_CAPTCHA_THRESHOLD", "2") or "2"),
            login_ip_captcha_threshold=int(get_env("SALESPILOT_LOGIN_IP_CAPTCHA_THRESHOLD", "6") or "6"),
            login_captcha_ttl_seconds=int(get_env("SALESPILOT_LOGIN_CAPTCHA_TTL_SECONDS", "180") or "180"),
            trust_proxy_headers=(get_env("SALESPILOT_TRUST_PROXY_HEADERS", "false") or "false").strip().lower() in {"1", "true", "yes"},
        )
