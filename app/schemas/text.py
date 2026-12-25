"""Text from outside. Half an emoji or a zero byte can't be stored, and would crash the request."""

import unicodedata
from typing import Annotated

from pydantic import AfterValidator, BeforeValidator, Field


def _is_broken(c: str) -> bool:
    return unicodedata.category(c) in ("Cs", "Cc") and c not in "\n\t"


def clean(value: object) -> object:
    if not isinstance(value, str):
        return value
    return "".join(c for c in value if not _is_broken(c)).strip()


def _refuse_broken(value: str) -> str:
    if any(_is_broken(c) for c in value):
        raise ValueError("has characters that can't be used")
    return value


Text = Annotated[str, BeforeValidator(clean)]
ShortText = Annotated[str, BeforeValidator(clean), Field(max_length=100)]
Allergy = Annotated[str, BeforeValidator(clean), Field(max_length=60)]
# Never changed silently, or the user could not log in again.
Password = Annotated[str, AfterValidator(_refuse_broken)]
