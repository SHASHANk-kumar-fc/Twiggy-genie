import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import TwiggyError
from app.models import AuthToken, Cart, User, now
from app.schemas.user import EvalProfile, ProfileIn, SignupIn
from app.services import rules
from app.services.geo import CITY_CENTRES, distance_km, find_city

LOGIN_DAYS = 7
MCP_DAYS = 45  # the live link must work until 31 January
EVAL_DAYS = 3


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${key.hex()}"


def check_password(password: str, stored: str) -> bool:
    salt, key = stored.split("$")
    attempt = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return secrets.compare_digest(attempt.hex(), key)


# Checked when the email is unknown, so both cases take the same time.
FAKE_HASH = hash_password("nobody")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_token(db: Session, user_id: str, days: int) -> str:
    token = secrets.token_urlsafe(32)
    db.add(
        AuthToken(
            token_hash=_hash_token(token),
            user_id=user_id,
            expires_at=now() + timedelta(days=days),
        )
    )
    return token


def user_id_for_token(db: Session, token: str) -> str | None:
    row = db.get(AuthToken, _hash_token(token))
    return row.user_id if row and row.expires_at > now() else None


def delete_token(db: Session, token: str) -> None:
    db.execute(delete(AuthToken).where(AuthToken.token_hash == _hash_token(token)))


def _city(name: str) -> str:
    city = find_city(name)
    if city is None:
        raise TwiggyError("UNKNOWN_CITY", f"We deliver in: {', '.join(CITY_CENTRES)}.", 422)
    return city


def apply_profile(user: User, profile: ProfileIn) -> None:
    user.name = profile.name.strip()
    user.address = profile.address.strip()
    user.city = _city(profile.city)
    user.diet = rules.clean_diet(profile.diet)
    user.allergens = rules.clean_allergens(profile.allergens)
    user.budget = profile.budget
    user.lat, user.lng = CITY_CENTRES[user.city]
    if profile.lat is not None and profile.lng is not None:
        if distance_km(user.lat, user.lng, profile.lat, profile.lng) > 60:
            raise TwiggyError("LOCATION_TOO_FAR", f"That location is not in {user.city}.", 422)
        user.lat, user.lng = profile.lat, profile.lng


def _save_new(db: Session, user: User) -> None:
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise TwiggyError("EMAIL_TAKEN", "An account with this email exists. Log in.") from None
    db.add(Cart(user_id=user.id))
    db.flush()


def signup(db: Session, data: SignupIn) -> str:
    user = User(email=data.email.strip().lower(), password_hash=hash_password(data.password))
    apply_profile(user, data)
    _save_new(db, user)
    return create_token(db, user.id, LOGIN_DAYS)


def login(db: Session, email: str, password: str) -> str:
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    stored = user.password_hash if user and user.password_hash else FAKE_HASH
    if not check_password(password, stored) or user is None:
        raise TwiggyError("WRONG_LOGIN", "The email or password is wrong.", 401)
    return create_token(db, user.id, LOGIN_DAYS)


def create_eval_user(db: Session, profile: EvalProfile) -> str:
    """A new user every time, so one test can never affect another."""
    old = now() - timedelta(days=EVAL_DAYS)
    db.execute(delete(User).where(User.is_eval, User.created_at < old))
    city = _city(profile.city)
    user = User(is_eval=True)
    apply_profile(
        user,
        ProfileIn(
            name="Test user",
            address=f"Test address, {city} city centre",
            city=city,
            diet=profile.diet,
            allergens=profile.allergens,
            budget=profile.budget,
        ),
    )
    _save_new(db, user)
    return create_token(db, user.id, EVAL_DAYS)
