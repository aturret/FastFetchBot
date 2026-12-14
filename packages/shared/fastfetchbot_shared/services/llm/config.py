"""LLM settings shared by every feature that calls a language model."""

from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

SUPPORTED_PROVIDERS = ("openai", "gemini")
DEFAULT_MODELS = {"openai": "gpt-5-nano"}  # gemini has no default: set LLM_MODEL


class LlmSettings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    # openai: any OpenAI-compatible API (OpenAI, DeepSeek, Qwen, OpenRouter, Ollama, ...)
    # gemini: Google Gemini via the google-genai SDK
    LLM_PROVIDER: str = "openai"
    LLM_API_KEY: Optional[str] = None
    # Only used by the openai provider, e.g. https://api.deepseek.com/v1
    LLM_BASE_URL: Optional[str] = None
    LLM_MODEL: Optional[str] = None
    # Model for post titles; a fast non-thinking model fits best. Empty -> LLM_MODEL
    LLM_TITLE_MODEL: Optional[str] = None
    # Seconds; callers with long jobs (article extraction) pass their own timeout
    LLM_TIMEOUT: float = 8.0
    # Legacy key, still used when LLM_PROVIDER=openai and LLM_API_KEY is unset
    OPENAI_API_KEY: Optional[str] = None

    @property
    def provider(self) -> str:
        return self.LLM_PROVIDER.strip().lower()

    @property
    def api_key(self) -> Optional[str]:
        if self.LLM_API_KEY:
            return self.LLM_API_KEY
        return self.OPENAI_API_KEY if self.provider == "openai" else None

    @property
    def model(self) -> Optional[str]:
        return self.LLM_MODEL or DEFAULT_MODELS.get(self.provider)

    @property
    def title_model(self) -> Optional[str]:
        return self.LLM_TITLE_MODEL or self.model


settings = LlmSettings()
