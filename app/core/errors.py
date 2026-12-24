import json


class TwiggyError(Exception):
    """A problem we expect. The code tells the AI what went wrong and the
    message tells it what to do next, so it never has to guess."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status

    def as_dict(self) -> dict[str, str]:
        return {"error": self.code, "message": self.message}

    def as_json(self) -> str:
        return json.dumps(self.as_dict())
