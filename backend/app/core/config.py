"""Configuración centralizada de FastAPI leyendo .env desde la raíz del repositorio."""

from __future__ import annotations

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"

    SOL_API_KEY: str = ""
    SOL_AI_API_URL: str = "https://api.buildsol.ai/v1/text-to-speech"
    SOL_AI_API_KEY: str = ""
    SOL_AI_VOICE_ID: str = ""

    @property
    def effective_sol_api_key(self) -> str:
        return self.SOL_API_KEY or self.SOL_AI_API_KEY

    DEFAULT_EXCHANGE_RATE_PEN: float = 3.75
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"
    APP_ENV: str = "development"
    BACKEND_API_TOKEN: str = ""
    ENABLE_DEMO_TOOLS: bool = True
    PRIVATE_DATA_ROOT: Path = ROOT_DIR

    @property
    def demo_tools_enabled(self) -> bool:
        return self.APP_ENV != "production" and self.ENABLE_DEMO_TOOLS

    @property
    def root_dir(self) -> Path:
        return ROOT_DIR

    @property
    def data_bronze(self) -> Path:
        return self.PRIVATE_DATA_ROOT / "data" / "bronze"

    @property
    def data_silver(self) -> Path:
        return self.PRIVATE_DATA_ROOT / "data" / "silver"

    @property
    def data_gold(self) -> Path:
        return self.PRIVATE_DATA_ROOT / "data" / "gold"

    @property
    def data_raw(self) -> Path:
        return self.PRIVATE_DATA_ROOT / "data_raw"

    @property
    def salaverry_plan(self) -> Path:
        path = self.data_raw / "unifilar_salaverry.png"
        if not path.is_file() and self.APP_ENV != "production":
            return ROOT_DIR / "frontend" / "public" / "unifilar_salaverry.png"
        return path

    @property
    def docs_dir(self) -> Path:
        return self.PRIVATE_DATA_ROOT / "docs"


settings = Settings()
