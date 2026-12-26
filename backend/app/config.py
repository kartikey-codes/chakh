"""All settings and business numbers in one place. Any of them can be set as an environment variable."""

from urllib.parse import urlparse

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///twiggy.db"
    # Render sets RENDER_EXTERNAL_URL by itself, so nothing needs configuring there.
    public_url: str = Field("http://localhost:8000", validation_alias=AliasChoices("PUBLIC_URL", "RENDER_EXTERNAL_URL"))

    web_dir: str = "../web/dist"  # the built web app

    # Genie's language model: any OpenAI-style chat API
    llm_api_key: str = ""
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    llm_model: str = "gemini-3.5-flash-lite"
    # Tried in order when the model above is busy or out of quota. Gemini counts quota for each model separately.
    llm_backup_models: str = "gemini-3.1-flash-lite,gemini-3.5-flash"  # not used with other services
    # A second service, off until this key is set. It is asked last, or first if openrouter_first is true.
    openrouter_api_key: str = ""
    openrouter_models: str = "prime-intellect/intellect-4:free,nvidia/nemotron-3.5-lightning:free"
    openrouter_first: bool = False
    max_tool_calls: int = 8  # in one turn
    # One more model call for each message, to catch allergies and limits that word matching misses.
    read_requests: bool = True
    chat_messages_per_minute: int = 15

    # Tracing. Leave the keys empty to turn it off.
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = "https://cloud.langfuse.com"  # the EU region; copy yours from the Langfuse settings page

    # The food graph: who may approve proposed facts (the email they sign in with; sign up first, then set this), and
    # the token that scripts/taster.py proposes with (from You > Create a token). See kitchen.py.
    head_taster: str = ""
    taster_token: str = ""

    # Login and tokens
    session_days: int = 7
    mcp_token_days: int = 30
    eval_token_days: int = 7
    login_attempts_per_minute: int = 10
    eval_tokens_per_minute: int = 60

    # Delivery time = prep time + travel time
    road_factor: float = 1.3  # roads are longer than a straight line
    speed_kmph: float = 25

    # Ordering rules
    high_value_total: int = 2000  # above this, place_order asks a second time
    confirmation_minutes: int = 5
    max_quantity: int = 50

    # Group orders
    group_hours: int = 3  # how long the link works
    group_max_people: int = 20
    group_joins_per_minute: int = 20

    # Order simulator: seconds after placing the order at which each status begins
    accepted_after: int = 20
    preparing_after: int = 120
    out_for_delivery_after: int = 240
    delivered_after: int = 420
    order_poll_seconds: float = 2  # how often live tracking looks for a change

    @property
    def sqlalchemy_url(self) -> str:
        """Neon and Render hand out postgres:// URLs; SQLAlchemy wants the driver named."""
        for prefix in ("postgres://", "postgresql://"):
            if self.database_url.startswith(prefix):
                return "postgresql+psycopg://" + self.database_url.removeprefix(prefix)
        return self.database_url

    @property
    def llm_models(self) -> list[tuple[str, str, str]]:
        """Every model to try, in order, as (base URL, key, model)."""
        on_gemini = "generativelanguage.googleapis.com" in self.llm_base_url
        names = [self.llm_model, *(self.llm_backup_models.split(",") if on_gemini else [])]
        found = [(self.llm_base_url, self.llm_api_key, m) for m in names] if self.llm_api_key else []
        if self.openrouter_api_key:
            url = "https://openrouter.ai/api/v1"
            second = [(url, self.openrouter_api_key, m) for m in self.openrouter_models.split(",")]
            found = second + found if self.openrouter_first else found + second
        return list(dict.fromkeys((url.rstrip("/"), key, m.strip()) for url, key, m in found if m.strip()))

    @property
    def public_host(self) -> str:
        return urlparse(self.public_url).netloc

    @property
    def is_https(self) -> bool:
        return self.public_url.startswith("https://")


settings = Settings()

# Used when a user gives no coordinates.
CITY_CENTRES: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
CITY_ALIASES = {"bangalore": "Bengaluru", "bombay": "Mumbai", "new delhi": "Delhi", "madras": "Chennai"}
