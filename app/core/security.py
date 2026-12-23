import secrets

from mcp.server.auth.provider import AccessToken

from app.core.config import settings


class DemoTokenVerifier:
    """Accepts one shared token. Piece 2 replaces this with a token per user."""

    async def verify_token(self, token: str) -> AccessToken | None:
        # compare_digest takes the same time for every wrong token,
        # so an attacker can't guess it one letter at a time.
        if secrets.compare_digest(token.encode(), settings.demo_token.encode()):
            return AccessToken(token=token, client_id="demo", scopes=[])
        return None
