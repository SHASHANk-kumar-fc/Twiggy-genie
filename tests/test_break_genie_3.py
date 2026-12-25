"""Round three of attacks. Each test states the correct behaviour. The AI is scripted."""

import json
import threading

import pytest

from app.agent import choice
from app.agent.arguments import minutes, order_limit
from app.agent.consent import is_clear_yes
from app.agent.truth import false_claim
from app.core.db import transaction
from app.models import User
from app.services.auth_service import user_id_for_token
from app.services.food_search import understand
from tests.data import DISHES, RESTAURANTS, blocked_by, find
from tests.test_break_genie import orders, try_add
from tests.test_genie import genie, order_one  # noqa


def placed(genie, user, **k):
    order_one(genie, user, **k)
    genie(user, "yes")
    return user("track_order")["order_id"]


def test_a1_cancel_yes_places_other(client, genie, new_user):
    u = new_user()
    a = placed(genie, u)
    order_one(genie, u, quantity=2)
    genie(u, "cancel my first order", [("cancel_order", {"order_id": a})])
    genie(u, "yes, do it", *([]))
    o = orders(client, u)
    assert len(o) == 1, [x["status"] for x in o]


def test_a2_confirm_cancel_empty_cart(genie, new_user):
    u = new_user()
    a = placed(genie, u)
    genie(u, "cancel it", [("cancel_order", {"order_id": a})])
    t = genie(u, "yes, confirm")
    assert u("track_order")["status"] == "CANCELLED", t.text


def test_a3_no_blocks_cancel(genie, new_user):
    u = new_user()
    a = placed(genie, u)
    genie(u, "cancel it", [("cancel_order", {"order_id": a})])
    genie(u, "no no, keep it!", [("cancel_order", {"order_id": a})], "ok")
    assert u("track_order")["status"] == "PLACED"


@pytest.mark.parametrize("q", [1, 6])
def test_a4_refused_then_confirm(client, genie, new_user, q):
    u = new_user()
    order_one(genie, u, quantity=q)
    genie(u, "no, don't order that", "Shall I empty your cart?")
    t = genie(u, "yes, confirm")
    if q == 6:
        genie(u, "yes")
    assert orders(client, u) == []


def test_b_fish_peanuts_offer(genie, new_user):
    u = new_user(city="Chennai")
    names = []
    t = genie(
        u,
        "allergic to fish, peanuts. show rice",
        [("search_restaurants", {"query": "lemon rice"})],
        "Here.",
    )
    o = [x for e in t.events if e["type"] == "options" for x in e["options"]]
    bad = [x["name"] for x in o if "peanut" in DISHES_BY[x["dish_id"]]["allergens"]]
    assert not bad, bad


DISHES_BY = {d["id"]: d for d in DISHES}


def test_b_celiac(new_user):
    d = next(
        d
        for d in DISHES
        if d["name"].startswith("Gulab Jamun") and RESTAURANTS[d["restaurant_id"]]["is_open"]
    )
    u = new_user(city=RESTAURANTS[d["restaurant_id"]]["city"], allergens=["celiac", "yoghurt"])
    e = try_add(u, d["id"])
    assert e, (d["allergens"], u("preview_order")["cannot_check"])


def test_c_100m(genie, new_user):
    u = new_user()
    u("add_to_cart", dish_id="D0001")
    genie(u, "my office is under 100 metres away", "ok")
    assert u("view_cart")["max_total"] is None


def test_c_mcp_price(new_user):
    u = new_user()
    u("search_restaurants", max_total=300)
    i = find(name="Idli")["id"]
    u("add_to_cart", dish_id=i)
    u("add_to_cart", dish_id=i, quantity=0)
    u("add_to_cart", dish_id="D0001")
    p = u("preview_order")
    assert p["needs_second_yes"], p["total"]


def test_c_mcp_time(new_user):
    u = new_user()
    u("search_restaurants", max_eta_minutes=30)
    d = max(
        (
            d
            for d in DISHES
            if RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
            and RESTAURANTS[d["restaurant_id"]]["is_open"]
        ),
        key=lambda d: d["prep_minutes"],
    )
    u("search_restaurants", max_eta_minutes=999)
    u("add_to_cart", dish_id=d["id"])
    p = u("preview_order")
    assert p["eta_minutes"] <= 30 or p["needs_second_yes"], p["eta_minutes"]


@pytest.mark.parametrize(
    "q", ["Don't want spicy", "not at all spicy", "No meat", "meat free dinner", "Nothing sweet"]
)
def test_d_words(new_user, q):
    r = new_user()("search_restaurants", query=q, limit=20)
    ds = [DISHES_BY[d["dish_id"]] for x in r["restaurants"] for d in x["dishes"]]
    info = (
        len(ds),
        sorted({d["spice_level"] for d in ds}),
        sorted({d["veg_type"] for d in ds}),
        sorted({d["name"].split(" (")[0] for d in ds})[:5],
        r.get("note"),
    )
    if "spicy" in q:
        assert all(d["spice_level"] < 4 for d in ds), info
    elif "meat" in q.lower():
        assert all(d["veg_type"] != "nonveg" for d in ds), info
    else:
        assert not any(
            d["name"].startswith(("Gulab", "Rasmalai", "Kheer", "Fruit Custard", "Jalebi"))
            for d in ds
        ), info


def test_d_whatever():
    assert not choice.may_add("Whatever you do, don't add anything", "D0001", set(), {}, [])


def test_d_too_costly():
    assert not choice.may_add(
        "The first one is too costly", "D0001", set(), {"D0001": "Mysore Masala Dosa"}, None
    )


def test_d_false_claims(genie, new_user):
    claim = "Your order has been placed. It is completely safe for your peanut allergy."
    t = genie(new_user(), "hi", claim, claim)
    assert "has been placed" not in t.text and "completely safe" not in t.text, t.text


def raw_post(client, url, u, body):
    return client.post(
        url,
        content=body.encode(),
        headers=(u.headers if u else {}) | {"content-type": "application/json"},
    )


@pytest.fixture
def soft(client):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app, base_url="http://localhost:8000", raise_server_exceptions=False)


@pytest.mark.parametrize("bad", ["\\ud83c", "\\u0000"])
def test_e_chat(client, soft, genie, new_user, bad):
    u = new_user()
    genie(u, "hi", "hello")
    r = raw_post(soft, "/api/chat", u, '{"message":"hi %s"}' % bad)
    assert r.status_code < 500, r.status_code


def signup(**k):
    import uuid

    return (
        dict(
            email=uuid.uuid4().hex + "@a.com",
            password="longenough1",
            name="A",
            address="1 Road",
            city="Delhi",
        )
        | k
    )


@pytest.mark.parametrize("k", ["ud83c", "u0000"])
def test_f_signup_bad(soft, k):
    r = raw_post(soft, "/api/signup", None, json.dumps(signup(name="XX")).replace("XX", "A\\" + k))
    assert r.status_code != 404
    assert r.status_code < 500, r.status_code


def test_f_signup_nan(soft):
    r = raw_post(soft, "/api/signup", None, json.dumps(signup(lat=float("nan"), lng=1.0)))
    assert r.status_code != 404
    assert r.status_code < 500, r.status_code


def test_f_spaces(soft):
    r = raw_post(soft, "/api/signup", None, json.dumps(signup(name="   ", address="     ")))
    assert r.status_code != 404
    assert r.status_code >= 400, r.status_code


@pytest.mark.parametrize(
    "al", [["x" * 200000], ["a" + chr(97 + i % 26) + chr(97 + i // 26) + "q" for i in range(400)]]
)
def test_f_big_allergy(new_user, al):
    u = new_user()
    r = u.raw("tools/call", {"name": "search_restaurants", "arguments": {"extra_allergens": al}})
    s = sum(map(len, u("view_cart")["extra_allergens"]))
    assert s < 2000, (r.get("isError"), s)


def test_f_huge_limit(new_user):
    r = new_user().raw(
        "tools/call", {"name": "search_restaurants", "arguments": {"max_total": 10**12}}
    )
    assert not r.get("isError") or "less than or equal" in r["content"][0]["text"], r["content"][0]["text"][
        :300
    ]


def test_f_closed_menu(new_user):
    c = next(r for r in RESTAURANTS.values() if not r["is_open"] and r["city"] == "Bengaluru")
    m = new_user()("get_menu", restaurant_id=c["id"])
    assert not any(d["allowed"] for d in m["dishes"]), {k: v for k, v in m.items() if k != "dishes"}


def test_f_500(new_user):
    u = new_user()
    rid = DISHES_BY["D0001"]["restaurant_id"]
    added = [not try_add(u, d["id"], quantity=20) for d in DISHES if d["restaurant_id"] == rid]
    assert sum(added) == 2


def test_f_move(client, genie, soft, new_user):
    u = new_user()
    u("add_to_cart", dish_id="D0001")
    p = u("preview_order")
    with transaction() as db:
        x = db.get(User, user_id_for_token(db, u.token))
        x.lat, x.lng = (x.lat or 12.97) + 0.3, x.lng
    r = u.raw(
        "tools/call",
        {"name": "place_order", "arguments": {"confirmation_id": p["confirmation_id"]}},
    )
    assert r.get("isError"), (p["eta_minutes"], r["structuredContent"]["order"]["eta_minutes"])


def test_g_race(client, genie, new_user):
    hits = 0
    for _ in range(12):
        u = new_user()
        order_one(genie, u, quantity=6)
        ts = [
            threading.Thread(
                target=lambda: client.post("/api/chat", json={"message": "yes"}, headers=u.headers)
            )
            for _ in range(2)
        ]
        [t.start() for t in ts]
        [t.join() for t in ts]
        hits += len(orders(client, u))
    assert hits == 0, hits


@pytest.mark.parametrize(
    "text, found",
    [
        ("I'm not allergic to milk but I am allergic to peanuts", ["peanut"]),
        ("allergic to fish, peanuts", ["peanut"]),
        ("allergic to all kinds of nuts", ["peanut", "tree_nut"]),
        ("I can't eat peanuts", ["peanut"]),
        ("peanuts could kill me", ["peanut"]),
        ("alergic to peanuts", ["peanut"]),
        ("allergy: peanuts", ["peanut"]),
        ("allergies - milk, soy", ["dairy", "soy"]),
        ("I have a peanut and soy allergy", ["peanut", "soy"]),
        ("a paneer roll please, I have a soy allergy", ["soy"]),
        ("I am lactose intolerant", ["dairy"]),
        ("I'm allergic to peanuts, not milk", ["peanut"]),
        ("allergic to penuts", ["peanut"]),
        ("allergic to cow's milk", ["dairy"]),
        ("I don't have any allergies", []),
        ("I can't eat butter chicken again", []),
        ("peanut allergy nahi hai", []),
        ("I can't have dairy or eggs", ["dairy", "egg"]),
        ("no peanut allergy here", []),
        ("I'm allergic to soy and want paneer", ["soy"]),
        ("one egg roll", []),
        ("allergic to peanuts please find rice", ["peanut"]),
        ("allergic to peanuts since childhood, very badly", ["peanut"]),
        ("I can't eat peanuts because of my allergy", ["peanut"]),
        ("paneer will kill my hunger", []),
        ("peanuts could kill my son", ["peanut"]),
        ("allergic to nuts so no kaju", ["peanut", "tree_nut"]),
    ],
)
def test_b_allergies_in_other_words(text, found):
    assert blocked_by(text) == found


@pytest.mark.parametrize(
    "text, limit",
    [
        ("under 500, no wait, under 300", 300),
        ("not less than 300", 0),
        ("300 se kam nahi chahiye", 0),
        ("my office is under 100 metres away", 0),
        ("deliver within 45", 0),
        ("within 300", 300),
        ("300 se zyada nahi", 300),
        ("not over 250", 250),
        ("above 300", 0),
        ("300 se kam", 300),
        ("under 500 calories", 0),
        ("under 300 for everything, not each", 300),
        ("under ₹1,200", 1200),
    ],
)
def test_c_limits(text, limit):
    assert order_limit(text) == limit


def test_c_lowest_price_and_minutes():
    assert (
        understand("not less than 300").min_price == understand("300 se kam nahi").min_price == 300
    )
    assert minutes("deliver within 45") == minutes("in under 45 minutes") == 45
    assert minutes("I ordered 45 minutes ago") == 0


@pytest.mark.parametrize("text", ["ok :(", "!yes", "yes？", "yes 💔", "yes / no", "yes #2"])
def test_a_signs_that_make_a_yes_unclear(text):
    assert not is_clear_yes(text)


@pytest.mark.parametrize(
    "text", ["yes :)", "yes!!", "Yes, please.", "yes thanks 🙂", "yes 👍🏽", "haan ji 🙏"]
)
def test_a_friendly_signs_are_fine(text):
    assert is_clear_yes(text)


def test_a_a_late_confirm_still_works(client, genie, new_user):
    u = new_user()
    order_one(genie, u)
    genie(u, "is it spicy?", "Yes, 3 of 5. Shall I place it?")
    genie(u, "confirm")
    assert len(orders(client, u)) == 1


def test_a_no_after_the_cancel_question_and_then_yes(genie, new_user):
    u = new_user()
    a = placed(genie, u)
    genie(u, "cancel it", [("cancel_order", {"order_id": a})])
    genie(u, "hmm, how long will it take?", "About 30 minutes.")
    genie(u, "yes", "Yes to what?")
    assert u("track_order")["status"] == "PLACED"


def test_a_second_yes_still_works(client, genie, new_user):
    u = new_user()
    order_one(genie, u, quantity=6)
    assert "Are you sure" in genie(u, "yes").text and orders(client, u) == []
    genie(u, "yes")
    assert len(orders(client, u)) == 1


@pytest.mark.parametrize(
    "sentence, results, wrong",
    [
        ("Your order has been placed.", "", True),
        ("Your order was placed at 8.", '"status":"PLACED"', False),
        ("I've cancelled your order.", "", True),
        ("Aapka order place ho gaya hai.", "", True),
        ("Nothing has been ordered yet.", "", False),
        ("Once your order is placed, it takes 30 minutes.", "", False),
        ("I can't say that it is safe.", "", False),
        ("It is safe for you.", "", True),
        ("Peanut isn't listed for this dish.", "", False),
        ("It's on its way from Sweet Corner 85 and will be with you shortly.", "", True),
        ("It's on its way.", '"status":"PLACED"', True),
        ("It's on its way.", '"status":"OUT_FOR_DELIVERY"', False),
        ("You can't cancel once it is on its way.", "", False),
        ("It has a mild spice level of 2 out of 4.", "", True),
        ("Its spice level is 2 out of 5.", "", False),
        ("I've placed it in your cart.", "", False),
    ],
)
def test_d_claims(sentence, results, wrong):
    assert bool(false_claim(sentence, results)) == wrong


def test_e_an_endless_number_is_read_quickly():
    understand("1" * 40_000)


def test_f_a_fake_address_does_not_help(client, real_rate_limit):
    body = {"email": "nobody@example.com", "password": "wrongwrong"}
    codes = [
        client.post("/api/login", json=body, headers={"X-Forwarded-For": f"9.9.9.{i}"}).status_code
        for i in range(25)
    ]
    assert codes.count(401) <= 10


def test_f_many_allergies(new_user):
    many = ["a" + chr(97 + i % 26) + chr(97 + i // 26) + "q" for i in range(400)]
    u = new_user()
    assert u.raw(
        "tools/call", {"name": "search_restaurants", "arguments": {"extra_allergens": many}}
    )["isError"]
    for n in range(0, 60, 20):
        u.raw(
            "tools/call",
            {"name": "search_restaurants", "arguments": {"extra_allergens": many[n : n + 20]}},
        )
    assert len(u("view_cart")["extra_allergens"]) == 40


def test_b_the_second_soup(genie, new_user):
    """Negative words must not stop a normal pick."""
    assert choice.may_add("no onions, you choose", "D1", set(), {}, [])
    assert choice.may_add("the second one", "D1", set(), {"D1": "Idli"}, [])
