from functools import lru_cache
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DEV_SECRET_KEY = "dev-secret-key-substituir-em-producao-min-32-chars"


class Settings(BaseSettings):
    """Configuração centralizada da aplicação MWENYU Saúde Digital."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Metadados da aplicação
    app_name: str = Field(default="MWENYU Saúde Digital")
    app_version: str = Field(default="0.1.0")
    app_env: str = Field(default="development")
    debug: bool = Field(default=True)
    demo_academic_mode: bool = Field(default=True)

    # Persistência (SQLite 3 centralizado via API)
    database_url: str = Field(default="sqlite:///./mwenyu.db")
    sqlite_busy_timeout_ms: int = Field(default=5000, ge=1000, le=30000)

    # Segurança, Sessões e CSRF (CP02 / ADR-007 + Endurecimento CP09)
    secret_key: str = Field(default=DEFAULT_DEV_SECRET_KEY, min_length=32)
    session_cookie_name: str = Field(default="mwenyu_session")
    session_max_age_seconds: int = Field(default=1800, ge=300)
    session_absolute_max_age_seconds: int = Field(default=28800, ge=1800)
    cookie_secure: bool = Field(default=False)
    csrf_header_name: str = Field(default="X-CSRF-Token")
    login_max_failed_attempts: int = Field(default=5, ge=3, le=10)
    login_lockout_minutes: int = Field(default=15, ge=1, le=120)
    login_ip_rate_limit_max_failures: int = Field(default=15, ge=3, le=100)
    login_ip_rate_limit_window_seconds: int = Field(default=60, ge=10, le=3600)
    consent_policy_version: str = Field(default="1.0")

    # Política HTTP, CORS e HSTS (CP09)
    cors_allowed_origins: str = Field(default="")
    hsts_enabled: bool = Field(default=True)
    hsts_max_age_seconds: int = Field(default=31536000, ge=300)

    # Política QR Code (PV-04 / ADR-008 — modo secundário bloqueado)
    qr_default_ttl_hours: int = Field(default=24, ge=1, le=168)
    qr_allow_third_party_pin: bool = Field(default=False)

    # Política de Videoconferência e Agendamento (PV-05 / ADR-006 + Aditamento CP05)
    allowed_video_domains: str = Field(
        default="meet.jit.si,meet.google.com,teams.microsoft.com,zoom.us"
    )
    default_video_provider_host: str = Field(default="meet.jit.si")
    video_embed_enabled: bool = Field(default=True)
    embeddable_video_domains: str = Field(default="meet.jit.si")
    appointment_timezone: str = Field(default="Africa/Luanda")
    appointment_default_duration_minutes: int = Field(default=30, ge=15, le=120)

    # Parâmetro técnico de supressão epidemiológica (valor definitivo pendente de PV-03)
    epidemio_suppression_threshold: int = Field(default=5, ge=1, le=50)

    # Parâmetros operacionais provisórios de retenção e backups (CP09 — sujeitos a PV-06)
    backup_retention_count: int = Field(default=14, ge=1, le=365)
    audit_log_retention_days: int = Field(default=365, ge=30, le=3650)

    @model_validator(mode="after")
    def validate_production_guardrails(self) -> "Settings":
        """Impede configurações inseguras em produção, wildcard CORS e PIN de terceiros (ADR-008 / CP09)."""
        if self.qr_allow_third_party_pin:
            raise ValueError(
                "QR_ALLOW_THIRD_PARTY_PIN não pode ser activado nesta fase (ADR-008 / PV-04)."
            )

        for origin in self.cors_allowed_origin_list:
            if origin == "*" or origin.endswith("*"):
                raise ValueError(
                    "CORS wildcard ('*') não é permitido com autenticação por sessão/cookies."
                )
            if not (origin.startswith("https://") or origin.startswith("http://localhost") or origin.startswith("http://127.0.0.1")):
                raise ValueError(
                    f"Origem CORS inválida ou insegura: {origin}. Utilize https:// (ou localhost em desenvolvimento)."
                )

        if self.app_env.strip().lower() == "production":
            if self.secret_key == DEFAULT_DEV_SECRET_KEY or "dev-secret" in self.secret_key.lower():
                raise ValueError("SECRET_KEY de desenvolvimento não é permitida em produção.")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE deve estar activo (true) em produção.")
            if self.debug:
                raise ValueError("DEBUG deve estar desactivado (false) em produção.")
            for origin in self.cors_allowed_origin_list:
                if not origin.startswith("https://"):
                    raise ValueError(
                        f"Em produção, todas as origens CORS devem utilizar HTTPS: {origin}"
                    )
        return self

    @property
    def cors_allowed_origin_list(self) -> list[str]:
        """Devolve a lista normalizada de origens CORS explicitamente autorizadas."""
        return [
            origin.strip().rstrip("/")
            for origin in self.cors_allowed_origins.split(",")
            if origin.strip()
        ]

    @property
    def allowed_video_domain_list(self) -> list[str]:
        """Devolve a lista normalizada de domínios autorizados para teleconsulta."""
        return [
            domain.strip().lower().rstrip(".")
            for domain in self.allowed_video_domains.split(",")
            if domain.strip()
        ]

    @property
    def embeddable_video_domain_list(self) -> list[str]:
        """Devolve apenas domínios autorizados para incorporação em iframe (subconjunto da lista branca)."""
        allowed = set(self.allowed_video_domain_list)
        result: list[str] = []
        for domain in self.embeddable_video_domains.split(","):
            clean = domain.strip().lower().rstrip(".")
            if clean and clean in allowed and clean not in result:
                result.append(clean)
        return result


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
