import asyncio
import json
import uuid

from sqlalchemy import event

from app.core.db import engine

PROFILE = {
    "name": "Meera", "address": "12 MG Road", "city": "Pune", "diet": "jain",
    "allergens": ["Milk", "cashews", "fish"], "budget": 500,
}


def signup(client, **changes):
    data = PROFILE | {"email": f"{uuid.uuid4().hex}@example.com", "password": "long-enough"}
    data |= changes
    return data, client.post("/api/signup", json=data)


def test_signup_login_and_profile(client):
    data, reply = signup(client)
    headers = {"Authorization": f"Bearer {reply.json()['token']}"}
    me = client.get("/api/me", headers=headers).json()
    assert me["diet"] == "jain"
    # Everyday words are matched to the names in the dataset.
    assert me["allergens"] == ["dairy", "fish", "tree_nut"]
    login = {"email": data["email"].upper(), "password": data["password"]}
    assert client.post("/api/login", json=login).status_code == 200
    assert client.post("/api/logout", headers=headers).status_code == 200
    assert client.get("/api/me", headers=headers).status_code == 401


def test_bad_logins_and_profiles(client):
    data, _ = signup(client)
    wrong = {"email": data["email"], "password": "not-this-one"}
    assert client.post("/api/login", json=wrong).status_code == 401
    assert signup(client, email=data["email"])[1].json()["error"] == "EMAIL_TAKEN"
    assert signup(client, password="short")[1].status_code == 422
    assert signup(client, city="Paris")[1].json()["error"] == "UNKNOWN_CITY"
    assert signup(client, diet="paleo")[1].json()["error"] == "UNKNOWN_DIET"


def test_password_and_token_are_never_stored(client):
    from sqlalchemy import select

    from app.core.db import transaction
    from app.models import AuthToken, User

    data, reply = signup(client)
    with transaction() as db:
        user = db.scalar(select(User).where(User.email == data["email"]))
        hashes = db.scalars(select(AuthToken.token_hash).where(AuthToken.user_id == user.id)).all()
        assert data["password"] not in user.password_hash
        assert reply.json()["token"] not in hashes


def test_eval_token_always_makes_a_clean_user(client, new_user):
    first, second = new_user(), new_user()
    first("add_to_cart", dish_id="D0001", quantity=1)
    assert first.token != second.token
    assert second("view_cart")["items"] == []


def test_seeding_twice_changes_nothing(client):
    from sqlalchemy import func, select

    from app.core.db import transaction
    from app.models import Dish, Restaurant
    from app.seed import seed

    seed()
    with transaction() as db:
        assert db.scalar(select(func.count()).select_from(Restaurant)) == 120
        assert db.scalar(select(func.count()).select_from(Dish)) == 3000


def test_too_many_logins_are_stopped(client, real_rate_limit):
    login = {"email": "nobody@example.com", "password": "guess"}
    codes = [client.post("/api/login", json=login).status_code for _ in range(12)]
    assert codes[0] == 401 and codes[-1] == 429


def test_demo_logins_from_the_readme_work(client):
    for email in ("meera@example.com", "ravi@example.com"):
        login = {"email": email, "password": "twiggy-demo"}
        assert client.post("/api/login", json=login).status_code == 200


def test_changes_are_saved_before_the_reply_is_sent(client):
    """A judge may use the token at once, so its user must already be in the database."""
    steps = []

    async def receive():
        return {"type": "http.request", "body": json.dumps({"diet": "veg", "city": "Pune"}).encode()}

    async def send(message):
        steps.append(message["type"])

    def saved(_):
        steps.append("saved")

    request = {
        "type": "http", "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": "/api/eval/token", "raw_path": b"/api/eval/token", "root_path": "", "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
        "client": ("test", 1), "server": ("localhost", 80),
    }
    event.listen(engine, "commit", saved)
    try:
        asyncio.run(client.app(request, receive, send))
    finally:
        event.remove(engine, "commit", saved)
    assert steps[:2] == ["saved", "http.response.start"]


def test_the_browser_never_keeps_an_old_page(client):
    for path in ("/", "/static/app.js?v=2", "/static/style.css?v=2"):
        reply = client.get(path)
        assert reply.status_code == 200 and reply.headers["cache-control"] == "no-cache"
    same = client.get("/static/app.js", headers={"If-None-Match": reply.headers["etag"]})
    assert same.status_code == 200  # another file
    etag = client.get("/static/app.js").headers["etag"]
    assert client.get("/static/app.js", headers={"If-None-Match": etag}).status_code == 304  # unchanged: nothing is sent
