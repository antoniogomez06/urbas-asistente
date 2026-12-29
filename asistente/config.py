from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Se lee de las variables de entorno o de un archivo .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://asistente:asistente@localhost:5433/asistente"
    rules_file: Path = ROOT / "normas" / "los-almendros.md"
    community: str = "Residencial Los Almendros"
    timezone: str = "Europe/Madrid"

    # Convierte texto en vectores. Se descarga una vez y funciona sin conexión ni GPU.
    # Es el que mejor sale de los cuatro que se comparan en evaluacion/buscar.py.
    embedding_model: str = "google/embeddinggemma-300m"

    # Sirve cualquier servicio que hable el formato de OpenAI: Ollama, Gemini, Groq, OpenAI...
    # Sin LLM_URL la aplicación funciona igual, pero responde solo con los artículos que encuentra.
    llm_url: str = ""
    llm_key: str = ""
    llm_model: str = ""
    llm_extra: dict = {}
    llm_timeout: float = 60

    max_steps: int = 5
    max_active_bookings: int = 3
    messages_per_hour: int = 30
