from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.db import Db
from app.core.security import RateLimit, bearer_token, current_user
from app.models import User
from app.schemas.text import ShortText
from app.schemas.user import (
    EvalProfile,
    LoginIn,
    ProfileIn,
    ProfileOut,
    SignupIn,
    TokenOut,
)
from app.services import auth_service

router = APIRouter(prefix="/api")
Me = Annotated[User, Depends(current_user)]
# High, or a stranger could lock someone out with a few wrong passwords.
logins_per_account = RateLimit(100)


def profile_out(user: User) -> ProfileOut:
    return ProfileOut.model_validate(user, from_attributes=True)


@router.post("/signup", dependencies=[Depends(RateLimit(10))])
def signup(data: SignupIn, db: Db) -> TokenOut:
    return TokenOut(token=auth_service.signup(db, data))


@router.post("/login", dependencies=[Depends(RateLimit(10))])
def login(data: LoginIn, db: Db) -> TokenOut:
    logins_per_account.check(data.email.lower())  # holds even if the address is faked
    return TokenOut(token=auth_service.login(db, data.email, data.password))


@router.post("/logout")
def logout(token: Annotated[str, Depends(bearer_token)], db: Db) -> dict[str, bool]:
    auth_service.delete_token(db, token)
    return {"ok": True}


@router.get("/me")
def get_profile(user: Me) -> ProfileOut:
    return profile_out(user)


@router.put("/me")
def update_profile(data: ProfileIn, user: Me, db: Db) -> ProfileOut:
    auth_service.apply_profile(user, data)
    return profile_out(user)


@router.delete("/me/others/{who}")
def forget_other_person(who: ShortText, user: Me) -> ProfileOut:
    user.others = [person for person in user.others or [] if person["who"] != who]
    return profile_out(user)


@router.post("/mcp-token")
def mcp_token(user: Me, db: Db) -> TokenOut:
    """A long-lasting token for Claude Desktop, Cursor or MCP Inspector."""
    return TokenOut(token=auth_service.create_token(db, user.id, auth_service.MCP_DAYS))


# Open by design: the judges' tests call it. The limit stops strangers flooding it.
@router.post("/eval/token", dependencies=[Depends(RateLimit(120))])
def eval_token(profile: EvalProfile, db: Db) -> TokenOut:
    return TokenOut(token=auth_service.create_eval_user(db, profile))
