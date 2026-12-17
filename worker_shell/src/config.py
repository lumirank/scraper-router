import socket
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# worker_shell project root; holds `.env` and `.state/`.
PROJECT_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_DIR / ".env"
ENV_EXAMPLE_FILE = PROJECT_DIR / ".env.example"
STATUS_FILE = PROJECT_DIR / ".state" / "status.json"
# Server websocket endpoint when SERVER_WS_URL is empty or unset.
DEFAULT_SERVER_WS_URL = "ws://127.0.0.1:8060/ws/worker"


class Settings(BaseSettings):
    """Worker settings, read from the environment and `worker_shell/.env`."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    server_ws_url: str = DEFAULT_SERVER_WS_URL
    worker_api_key: str
    worker_id: str = socket.gethostname()

    firecrawl_url: str = "http://localhost:3002"
    firecrawl_api_key: str = ""
    firecrawl_scrape_path: str = "/v2/scrape"
    firecrawl_map_path: str = "/v2/map"
    firecrawl_timeout_seconds: float = 300.0

    queue_capacity: int = 4
    queue_concurrency: int = 4

    reconnect_min_seconds: float = 1.0
    reconnect_max_seconds: float = 60.0

    log_level: str = "INFO"

    @field_validator("server_ws_url")
    @classmethod
    def _default_server_ws_url(cls, value: str) -> str:
        return value or DEFAULT_SERVER_WS_URL

    @field_validator("worker_id")
    @classmethod
    def _default_worker_id(cls, value: str) -> str:
        return value or socket.gethostname()
