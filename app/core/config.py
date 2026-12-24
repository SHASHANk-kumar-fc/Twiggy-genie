import os


class Settings:
    def __init__(self) -> None:
        # Render sets this to our public domain. It is empty on a laptop.
        self.public_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")
        self.database_url = self._database_url()

        # openai, or gemini for its free tier
        self.ai_provider = os.environ.get("AI_PROVIDER", "openai").strip().lower()
        if self.ai_provider not in ("openai", "gemini"):
            raise RuntimeError("AI_PROVIDER must be openai or gemini")
        self.gemini_api_key = os.environ.get("GEMINI_API_KEY", "")
        self.gemini_model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
        self.openai_api_key = os.environ.get("OPENAI_API_KEY", "")
        self.openai_model = os.environ.get("OPENAI_MODEL", "gpt-6.1-terra")
        self.openai_reasoning_effort = os.environ.get("OPENAI_REASONING_EFFORT", "low")

    def _database_url(self) -> str:
        url = os.environ.get("DATABASE_URL", "")
        if not url:
            if self.public_host:
                raise RuntimeError("DATABASE_URL must be set on the live server")
            return "sqlite:///./twiggy.db"
        # Neon gives postgresql://..., SQLAlchemy also needs the driver's name.
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix):]
        return url

    @property
    def ai_key(self) -> str:
        return self.gemini_api_key if self.ai_provider == "gemini" else self.openai_api_key

    @property
    def allowed_hosts(self) -> list[str]:
        hosts = ["localhost:*", "127.0.0.1:*"]
        if self.public_host:
            hosts.append(self.public_host)
        return hosts


settings = Settings()
