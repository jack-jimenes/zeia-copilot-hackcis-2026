"""Configuración centralizada de FastAPI leyendo .env desde la raíz del repositorio."""

from __future__ import annotations

from pathlib import Path
import secrets
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]
DEV_JWT_SECRET = secrets.token_urlsafe(48)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_DYNAMIC_AGENT: bool = False
    GEMINI_AGENT_DAILY_TOKENS: int = Field(default=60000, ge=0)
    GEMINI_IMAGE_MODEL: str = "gemini-3.1-flash-image"
    FLOORPLAN_IMAGE_MODE: Literal["auto", "svg"] = "auto"
    CAD_CLUSTER_EPS: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    CAD_COLUMN_TOLERANCE: float | None = Field(default=None, gt=0, allow_inf_nan=False)

    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_BUCKET: str = "zeia-assets"
    APP_ENV: str = "development"
    RAILWAY_ENVIRONMENT: str = ""
    STORAGE_DIR: Path = ROOT_DIR / ".zeia-storage"
    JWT_SECRET: str = ""
    JWT_EXPIRES_HOURS: int = Field(default=72, gt=0)
    DEMO_EMAIL: str = ""
    DEMO_PASSWORD: str = ""
    ADMIN_USER_IDS: str = ""
    IOT_HISTORICAL_SITE_IDS: str = ""
    IOT_BASE_SITE_ID: str = ""

    @property
    def use_supabase(self) -> bool:
        return bool(self.SUPABASE_URL and self.SUPABASE_SERVICE_ROLE_KEY)

    @model_validator(mode="after")
    def validate_deployment(self) -> Settings:
        if bool(self.SUPABASE_URL) != bool(self.SUPABASE_SERVICE_ROLE_KEY):
            raise ValueError("Configura SUPABASE_URL y SUPABASE_SERVICE_ROLE_KEY juntas.")
        if self.JWT_SECRET and len(self.JWT_SECRET.encode()) < 32:
            raise ValueError("JWT_SECRET debe tener al menos 32 bytes.")
        if not self.JWT_SECRET and (
            self.use_supabase or self.RAILWAY_ENVIRONMENT or self.APP_ENV.lower() not in {"development", "test"}
        ):
            raise ValueError("Configura JWT_SECRET antes de iniciar el servicio.")
        return self

    @property
    def jwt_signing_key(self) -> str:
        return self.JWT_SECRET or DEV_JWT_SECRET

    SOL_API_KEY: str = ""
    SOL_AI_API_URL: str = "https://api.buildsol.ai/v1/text-to-speech"
    SOL_AI_API_KEY: str = ""
    SOL_AI_VOICE_ID: str = ""

    @property
    def effective_sol_api_key(self) -> str:
        return self.SOL_API_KEY or self.SOL_AI_API_KEY

    DEFAULT_EXCHANGE_RATE_PEN: float = 3.75
    CORS_ORIGINS: str = (
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:3001,http://127.0.0.1:3001,"
        "http://100.114.117.97:3000"
    )

    @property
    def root_dir(self) -> Path:
        return ROOT_DIR

    @property
    def data_bronze(self) -> Path:
        return ROOT_DIR / "data" / "bronze"

    @property
    def data_silver(self) -> Path:
        return ROOT_DIR / "data" / "silver"

    @property
    def data_gold(self) -> Path:
        return ROOT_DIR / "data" / "gold"

    @property
    def data_raw(self) -> Path:
        return ROOT_DIR / "data_raw"

    @property
    def docs_dir(self) -> Path:
        return ROOT_DIR / "docs"


settings = Settings()
