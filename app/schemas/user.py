from pydantic import BaseModel, Field

from app.schemas.text import Allergy, Password, ShortText, Text


class ProfileIn(BaseModel):
    name: Text = Field(min_length=1, max_length=80)
    address: Text = Field(min_length=3, max_length=200)
    city: ShortText
    diet: ShortText = "nonveg"
    allergens: list[Allergy] = Field(default=[], max_length=20)
    budget: int | None = Field(default=None, ge=1, le=100_000)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)


class SignupIn(ProfileIn):
    email: Text = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: Password = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: Text = Field(max_length=200)
    password: Password = Field(max_length=128)


class EvalProfile(BaseModel):
    diet: ShortText = "nonveg"
    allergens: list[Allergy] = Field(default=[], max_length=20)
    city: ShortText = "Bengaluru"
    budget: int | None = Field(default=None, ge=1, le=100_000)


class TokenOut(BaseModel):
    token: str


class OtherPerson(BaseModel):
    who: str
    foods: list[str]


class ProfileOut(BaseModel):
    name: str
    email: str | None
    address: str
    city: str
    diet: str
    allergens: list[str]
    budget: int | None
    others: list[OtherPerson] | None  # allergies of other people, told in a chat
