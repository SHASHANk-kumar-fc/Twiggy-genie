import os


class Settings:
    def __init__(self) -> None:
        # Fails at startup if the token is missing, so we never run unprotected.
        self.demo_token = os.environ["DEMO_TOKEN"]
        # Render sets this to our public domain. It is empty on a laptop.
        self.public_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")

    @property
    def allowed_hosts(self) -> list[str]:
        hosts = ["localhost:*", "127.0.0.1:*"]
        if self.public_host:
            hosts.append(self.public_host)
        return hosts


settings = Settings()
