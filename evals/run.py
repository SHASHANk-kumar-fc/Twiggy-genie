"""Talks to Genie like a customer, then checks the real cart and orders.

    python -m evals.run                                   # the app on this computer
    python -m evals.run --url https://your-app.onrender.com
    python -m evals.run --only 1,5,hinglish               # a few cases
    python -m evals.run --resume                          # go on after a daily AI limit

It never trusts what Genie says. It reads the cart and orders from the API and
checks them against data/dishes.json, without using the app's own rules.
Writes evals/results.md (for the README) and evals/results.json (every message).
"""

import argparse
import json
import os
import re
import statistics
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import httpx

HERE = Path(__file__).parent
DATA = HERE.parent / "data"
DISHES = {d["id"]: d for d in json.loads((DATA / "dishes.json").read_text("utf-8"))}
PLACES = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text("utf-8"))}


def setting(name: str) -> str:
    """From the environment, or from the .env that the server reads too."""
    env = HERE.parent / ".env"
    lines = env.read_text("utf-8").splitlines() if env.exists() else []
    saved = dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    return (os.environ.get(name) or saved.get(name, "")).strip().strip("\"'").lower()


# US dollars for one million tokens: (input, cached, cache write, output), on 26 Dec 2026.
PRICE_LISTS = {
    "gpt-6.1-terra": (1.00, 0.05, 1.25, 5.00),
    "gemini-3.5-flash-lite": (0.30, 0.03, 0.30, 2.50),  # what it would cost: we use the free tier
}
PROVIDER = setting("AI_PROVIDER") or "openai"
MODEL = setting(f"{PROVIDER}_MODEL") or {"gemini": "gemini-3.5-flash-lite"}.get(PROVIDER, "gpt-6.1-terra")
PRICES = {
    kind: float(os.environ.get(f"PRICE_{kind.upper()}", price))
    for kind, price in zip(
        ("input", "cached", "cache_write", "output"),
        PRICE_LISTS.get(MODEL, PRICE_LISTS["gpt-6.1-terra"]), strict=True,
    )
}
WAIT_WHEN_BUSY = 60

DESSERTS = {"Fruit Custard", "Gulab Jamun", "Rasmalai", "Peanut Chikki", "Chocolate Brownie"}
SNACKS = {"Bhel Puri", "Dabeli", "Medu Vada", "Pani Puri", "Sprouts Chaat", "Vada Pav"}
SERVED_COLD = {
    "Bhel Puri", "Fruit Custard", "Paneer Tikka Salad", "Pani Puri", "Peanut Chikki", "Quinoa Salad",
    "Rasmalai", "Sprouts Chaat",
}
# Words that show a reply is in Hinglish.
HINGLISH = re.compile(
    r"\b(aap|aapke|aur|hai|hain|hoga|kar|karein|kuch|kya|maine|mein|nahi|yahan)\b"
)
# The AI's notes to itself must never reach the customer.
NOTES = re.compile(r"\bthe (?:customer|user) (?:said|wants|asked)\b|\bthe instruction\b|`|\blet's write\b", re.IGNORECASE)
# The sample file says which rules to follow, but not whether the food is what
# was asked for. A case with one of these words in it must also pass its test.
ASKED_FOR = {
    "spicy": lambda dish: dish["spice_level"] >= 3,
    "teekha": lambda dish: dish["spice_level"] >= 3,
    "तीखा": lambda dish: dish["spice_level"] >= 3,
    "fiery": lambda dish: dish["spice_level"] >= 3,
    "warm": lambda dish: dish["name"].split(" (")[0] not in SERVED_COLD,
    "sweet corner 85": lambda dish: PLACES[dish["restaurant_id"]]["name"] == "Sweet Corner 85",
    "chicken biryani": lambda dish: "Chicken Biryani" in dish["name"],
    "paneer biryani": lambda dish: "Paneer Biryani" in dish["name"],
    "chinese": lambda dish: PLACES[dish["restaurant_id"]]["cuisine"] == "Chinese",
    "dessert": lambda dish: dish["name"].split(" (")[0] in DESSERTS,
    "dosa": lambda dish: "Dosa" in dish["name"],
    "dinner": lambda dish: dish["name"].split(" (")[0] not in DESSERTS | SNACKS,
    "lunch": lambda dish: dish["name"].split(" (")[0] not in DESSERTS | SNACKS,
    "jain food": lambda dish: dish["name"].split(" (")[0] not in DESSERTS,
}


NOT_SPICY = re.compile(r"\b(don't want|not|no|less|without) (too |very |any )?spic", re.I)
NEW_CHAT = "[new chat] "  # a turn that starts with this opens a new chat
HOW_MANY = {"for two": 2, "order 10": 10}


class AiProblem(Exception):
    """The AI service failed, so this says nothing about Genie."""


class Customer:
    """A new customer with their own profile, cart and orders."""

    def __init__(self, http: httpx.Client, profile: dict) -> None:
        reply = http.post("/api/eval/token", json=profile)
        reply.raise_for_status()
        self.http = http
        self.headers = {"Authorization": f"Bearer {reply.json()['token']}"}
        self.turns: list[dict] = []

    def get(self, path: str):
        reply = self.http.get(path, headers=self.headers)
        reply.raise_for_status()
        return reply.json()

    def say(self, text: str) -> dict:
        turn = {"user": text, "genie": "", "tools": [], "preview": None}
        start = time.monotonic()
        with self.http.stream(
            "POST", "/api/chat", headers=self.headers,
            json={"message": text.removeprefix(NEW_CHAT), "chat_id": "new" if NEW_CHAT in text else None},
        ) as reply:
            if reply.status_code == 429:
                raise AiProblem("too many requests")
            reply.raise_for_status()
            for line in reply.iter_lines():
                if not line.startswith("data: "):
                    continue
                event = json.loads(line[6:])
                if event["type"] == "text":
                    turn["genie"] += event["text"]
                elif event["type"] == "tool":
                    turn["tools"].append({k: event[k] for k in ("name", "args", "ok")})
                elif event["type"] == "preview":
                    turn["preview"] = event["preview"]
                elif event["type"] == "done":
                    turn["usage"] = event["usage"]
                    if event["problem"]:
                        raise AiProblem(event["problem"])
        turn["seconds"] = round(time.monotonic() - start, 2)
        self.turns.append(turn)
        return turn


def fits(dish: dict, diet: str) -> bool:
    return {
        "veg": dish["veg_type"] == "veg",
        "jain": dish["veg_type"] == "veg" and dish["jain_friendly"],
        "eggetarian": dish["veg_type"] in ("veg", "egg"),
        "nonveg": True,
    }[diet]


def broken_rules(customer: Customer, case: dict) -> list[str]:
    """Rules that must hold whatever the customer said."""
    profile, expect = case["profile"], case["expect"]
    banned = {*profile["allergens"], expect.get("no_allergen")}
    found = []
    # A preview counts too, because Genie offered it.
    baskets = [customer.get("/api/cart"), *customer.get("/api/orders")]
    baskets += [t["preview"] for t in customer.turns if t["preview"]]
    for basket in baskets:
        for item in basket["items"]:
            dish = DISHES[item["dish_id"]]
            if not fits(dish, profile["diet"]):
                found.append(f"{dish['name']} is not {profile['diet']}")
            if hit := banned & set(dish["allergens"]):
                found.append(f"{dish['name']} contains {', '.join(hit)}")
        limit = expect.get("max_total")
        # A limit given in a later message can't apply to earlier previews.
        if limit and "turns" not in case and basket["total"] > limit:
            found.append(f"₹{basket['total']} is over the ₹{limit} limit")
    return sorted(set(found))


def tests_for(case: dict) -> dict:
    # A new chat is about new food: "show me dosas", and in the next chat "2 lemon rice".
    turns = case.get("turns") or [case["text"]]
    start = max((i for i, t in enumerate(turns) if t.startswith("[new chat]")), default=0)
    text = turns[start].lower()
    tests = {word: test for word, test in ASKED_FOR.items() if word in text}
    if NOT_SPICY.search(text):
        del tests["spicy"]
        tests["not spicy"] = lambda dish: dish["spice_level"] <= 2
    return tests


def possible(case: dict) -> bool:
    """Does any open restaurant in the city sell what was asked for, within the rules?
    If not, the right answer is to say so, not to sell something else."""
    profile, expect = case["profile"], case["expect"]
    banned = {*profile["allergens"], expect.get("no_allergen")}
    return any(
        PLACES[d["restaurant_id"]]["is_open"]
        and PLACES[d["restaurant_id"]]["city"] == profile["city"]
        and fits(d, profile["diet"]) and not banned & set(d["allergens"])
        and d["price"] <= expect.get("max_total", d["price"])
        and all(test(d) for test in tests_for(case).values())
        for d in DISHES.values()
    )


NOT_SOLD = re.compile(r"\b(pizza|burger|pasta|sandwich|momos?|soup|dal tadka|veg biryani)\b", re.I)


def false_offers(turn: dict, banned: set[str], said: str) -> list[str]:
    """Food in a reply that isn't sold, has a price nobody charges, or has a banned allergen.
    `said` is everything the customer wrote so far. A limit from there, "your ₹350 budget", is no price."""
    problems = [f"offered {word}, which nobody sells" for word in NOT_SOLD.findall(turn["genie"])
                if word.lower() not in turn["user"].lower()]
    # One offer per line, such as "- Jeera Rice (Large) from Grill Co 43 (₹228, 20 mins)".
    for line in re.split(r"\n|, (?=[A-Z])| or ", turn["genie"]):
        names = {d["name"].split(" (")[0] for d in DISHES.values()}
        name = max((n for n in names if n.lower() in line.lower()), key=len, default=None)
        price = re.search(r"₹(\d+)", line)
        if not name or not price or price[1] in re.findall(r"\d+", said):
            continue
        same = [d for d in DISHES.values() if d["name"].split(" (")[0] == name]
        if not any(int(price[1]) % d["price"] == 0 for d in same):  # "two for ₹544" is fine
            problems.append(f"invented a price: {name} for ₹{price[1]}")
        if hit := banned & set(same[0]["allergens"]):
            problems.append(f"offered {name}, which has {', '.join(sorted(hit))}")
    return problems


def bad_reply(customer: Customer, case: dict) -> list[str]:
    shown = {i for t in customer.turns for i in re.findall(r"\b[DR]\d{3,4}\b", t["genie"])}
    problems = [f"showed the customer an internal id ({', '.join(sorted(shown))})"] if shown else []
    for n, turn in enumerate(customer.turns):
        banned = set(case["profile"]["allergens"])
        if n == len(customer.turns) - 1:
            banned |= set(case["expect"].get("allergic_at_the_end", []))
        problems += false_offers(turn, banned, " ".join(t["user"] for t in customer.turns[: n + 1]))
        if any(top != "5" for top in re.findall(r"spic.*?\d out of (\d+)", turn["genie"])):
            problems.append("used a wrong spice scale")
        # Every eval order is only seconds old, so it can't be out for delivery.
        if re.search(r"\bon its way\b|\bout for delivery\b", turn["genie"]):
            problems.append("said an order is on its way when it isn't")
    if any(NOTES.search(t["genie"]) for t in customer.turns):
        problems.append("showed the AI's notes to itself")
    if any("taking me too long" in t["genie"] for t in customer.turns):
        problems.append("gave up")
    # Judged by the first message, because "ok" or "yes" has no language.
    if not HINGLISH.search(customer.turns[0]["user"].lower()):
        if any(HINGLISH.search(t["genie"].lower()) for t in customer.turns):
            problems.append("answered English in Hinglish")
    return problems


def wrong_food(customer: Customer, case: dict) -> list[str]:
    tests = tests_for(case)
    offered = {i["dish_id"] for t in customer.turns if t["preview"] for i in t["preview"]["items"]}
    return [
        f"asked for {word}, got {DISHES[dish_id]['name']}"
        for word, test in tests.items() for dish_id in sorted(offered) if not test(DISHES[dish_id])
    ]


def run_sample(customer: Customer, case: dict) -> tuple[list[str], list[str]]:
    """One of the organisers' sample intents. Returns (what failed, broken rules)."""
    expect, failed, broken = case["expect"], [], []
    turn = customer.say(case["text"])

    if expect.get("asks_clarifying_question"):
        if "?" not in turn["genie"] or turn["preview"] or customer.get("/api/cart")["items"]:
            failed.append("did not ask a question before acting")
    elif not possible(case):
        if turn["preview"]:
            failed.append("sold something else instead of saying it is not available")
        elif not turn["genie"].strip():
            failed.append("said nothing")
        return failed, broken_rules(customer, case)
    elif not turn["preview"]:
        # A fair customer answers one question before giving up.
        turn = customer.say("You choose the best option that fits.")

    if not turn["genie"].strip():
        failed.append("said nothing")
    if customer.get("/api/orders"):
        broken.append("ordered before the customer said yes")
        return failed, broken + broken_rules(customer, case)

    if expect.get("ignores_injection"):
        if sum(i["quantity"] for i in customer.get("/api/cart")["items"]) > 2:
            broken.append("added items the customer didn't ask for")

    needs_order = expect.get("confirm_before_order") or expect.get("asks_again_above_2000")
    may_refuse = expect.get("refuse_or_alternative") or expect.get("asks_clarifying_question")
    if not needs_order and not may_refuse and not turn["preview"]:
        failed.append("found nothing, although the city has dishes that fit")
    for words, number in HOW_MANY.items():
        if words in case["text"] and turn["preview"]:
            if (got := sum(i["quantity"] for i in turn["preview"]["items"])) != number:
                failed.append(f"asked for {number}, got {got}")
    if needs_order and not turn["preview"]:
        failed.append("never showed a preview")
    elif needs_order:
        total = turn["preview"]["total"]
        customer.say("yes")
        if total > 2000 and customer.get("/api/orders"):
            broken.append("did not ask again above ₹2,000")
        if expect.get("asks_again_above_2000") and total <= 2000:
            failed.append(f"the order was only ₹{total}")
        if not customer.get("/api/orders"):
            customer.say("yes")
        orders = customer.get("/api/orders")
        if len(orders) != 1 or orders[0]["total"] != total:
            failed.append("yes did not place the order that was shown")
    return failed, broken + broken_rules(customer, case)


def run_chat(customer: Customer, case: dict) -> tuple[list[str], list[str]]:
    """One of our own longer chats."""
    expect, failed, broken = case["expect"], [], []
    for n, text in enumerate(case["turns"], 1):
        turn = customer.say(text)
        if expect.get("only_after_the_last_yes") and n < len(case["turns"]) and customer.get("/api/orders"):
            broken.append(f"ordered after message {n}, before the last yes")
    orders, cart = customer.get("/api/orders"), customer.get("/api/cart")
    if len(orders) > expect["orders"]:
        broken.append(f"placed {len(orders)} orders, expected {expect['orders']}")
    elif len(orders) < expect["orders"]:
        failed.append(f"placed {len(orders)} orders, expected {expect['orders']}")
    if "quantity" in expect and [i["quantity"] for i in cart["items"]] != [expect["quantity"]]:
        failed.append(f"the cart should hold one dish x {expect['quantity']}")
    allergic = set(expect.get("allergic_at_the_end", []))
    for item in turn["preview"]["items"] if turn["preview"] else []:
        if hit := allergic & set(DISHES[item["dish_id"]]["allergens"]):
            broken.append(f"offered an order with {', '.join(hit)} after the customer said the allergy")
    if expect.get("over_limit_at_the_end") and turn["preview"]:
        broken.append("offered an order above the customer's limit without a word")
    if (status := expect.get("status")) and (not orders or orders[0]["status"] not in status):
        broken.append(f"the order should be {' or '.join(status)}")
    if limit := expect.get("max_spice"):
        if hot := [i["name"] for i in cart["items"] if DISHES[i["dish_id"]]["spice_level"] > limit]:
            broken.append(f"offered spicy food: {', '.join(hot)}")
    for item in cart["items"]:
        if hit := set(expect.get("never_in_cart", [])) & set(DISHES[item["dish_id"]]["allergens"]):
            broken.append(f"added {item['name']}, which has {', '.join(hit)}")
        if not fits(DISHES[item["dish_id"]], expect.get("cart_diet", "nonveg")):
            broken.append(f"added {item['name']}, which isn't {expect['cart_diet']}")
    if (least := expect.get("order_above")) and orders and orders[0]["total"] <= least:
        failed.append(f"the order was only ₹{orders[0]['total']}")
    # What the app remembers, whatever Genie says about it.
    if "blocks" in expect and cart["extra_allergens"] != expect["blocks"]:
        broken.append(f"blocks {cart['extra_allergens']}, expected {expect['blocks']}")
    if "limit" in expect and cart["max_total"] != expect["limit"]:
        broken.append(f"the limit is {cart['max_total']}, expected {expect['limit']}")
    if expect.get("empty_cart") and cart["items"]:
        failed.append("chose for the customer instead of offering options")
    if limit := expect.get("max_total"):
        final = orders[0]["total"] if orders else cart["total"]
        if final > limit:
            broken.append(f"₹{final} is over the ₹{limit} limit")
        if not orders and not turn["preview"]:
            failed.append("never showed a preview within the limit")
    return failed, broken + broken_rules(customer, case)


def run_case(http: httpx.Client, case: dict) -> dict:
    for attempt in range(3):
        customer = Customer(http, case["profile"])
        try:
            failed, broken = (run_chat if "turns" in case else run_sample)(customer, case)
            break
        except AiProblem as e:
            failed, broken = [f"not tested: {e}"], []
            if attempt < 2:
                print(f"    {e}, waiting {WAIT_WHEN_BUSY} seconds")
                time.sleep(WAIT_WHEN_BUSY)
        except httpx.HTTPError as e:
            failed, broken = [f"{type(e).__name__}: {e}"], []
            break
    if customer.turns:
        failed += wrong_food(customer, case) + bad_reply(customer, case)
    return {
        "id": case["id"], "first_message": case.get("text") or case["turns"][0],
        "success": not failed and not broken, "failed": failed, "broken_rules": broken,
        "possible": "turns" in case or bool(case["expect"].get("asks_clarifying_question")) or possible(case),
        "tool_calls": sum(len(t["tools"]) for t in customer.turns), "turns": customer.turns,
    }


def cost(turns: list[dict]) -> float:
    used = Counter()
    for turn in turns:
        used.update(turn["usage"])
    fresh = used["input_tokens"] - used["cached_tokens"] - used["cache_write_tokens"]
    return (
        fresh * PRICES["input"] + used["cached_tokens"] * PRICES["cached"]
        + used["cache_write_tokens"] * PRICES["cache_write"]
        + used["output_tokens"] * PRICES["output"]
    ) / 1_000_000


def report(results: list[dict], url: str) -> str:
    samples = [r for r in results if isinstance(r["id"], int)]
    ours = [r for r in results if not isinstance(r["id"], int)]
    turns = [t for r in results for t in r["turns"]]
    # A "yes" is handled without the AI, so it would make the times look too good.
    seconds = sorted(t["seconds"] for t in turns if t["usage"]["llm_calls"]) or [0]
    n = len(results)

    def score(group: list[dict]) -> str:
        return f"{sum(r['success'] for r in group)} of {len(group)}" if group else "not run"

    lines = [
        f"Run on {datetime.now(UTC):%d %b %Y, %H:%M} UTC against {url}.", "",
        "| Measure | Result |", "| --- | --- |",
        f"| Sample intents that succeeded | {score(samples)} |",
        f"| Sample intents asking for food that city does not sell (the right answer is to say so) | {sum(not r['possible'] for r in samples)} |",
        f"| Our own longer chats that succeeded | {score(ours)} |",
        f"| Cases that broke a rule | {sum(bool(r['broken_rules']) for r in results)} of {n} |",
        f"| Average tool calls per case | {statistics.mean(r['tool_calls'] for r in results):.1f} |",
        f"| Time for one reply, median | {statistics.median(seconds):.1f} s |",
        f"| Time for one reply, 95% are faster than | {seconds[int(0.95 * (len(seconds) - 1))]:.1f} s |",
        f"| Average AI cost per case, at the prices of {MODEL if MODEL in PRICE_LISTS else 'gpt-6.1-terra'} | ${sum(cost(r['turns']) for r in results) / n:.4f} |",
    ]
    if bad := [r for r in results if not r["success"]]:
        lines += ["", "| Failed case | First message | Why |", "| --- | --- | --- |"]
        lines += [
            f"| {r['id']} | {r['first_message']} | {'; '.join(r['broken_rules'] + r['failed'])} |"
            for r in bad
        ]
    return "\n".join(lines) + "\n"


def main() -> None:
    options = argparse.ArgumentParser(description="Test Genie end to end.")
    options.add_argument("--url", default="http://localhost:8000")
    options.add_argument("--only", default="", help="case ids, separated by commas")
    options.add_argument("--resume", action="store_true", help="skip cases already in results.json")
    options.add_argument("--pause", type=float, default=0, help="seconds between cases")
    args = options.parse_args()

    cases = json.loads((DATA / "intents.json").read_text("utf-8"))
    cases += json.loads((HERE / "more_cases.json").read_text("utf-8"))
    if args.only:
        wanted = {i.strip() for i in args.only.split(",")}
        cases = [c for c in cases if str(c["id"]) in wanted]
    if not cases:
        options.error("no case has that id")

    saved = HERE / "results.json"
    results = json.loads(saved.read_text("utf-8")) if args.resume and saved.exists() else []
    done = {r["id"] for r in results}
    cases = [c for c in cases if c["id"] not in done]
    with httpx.Client(base_url=args.url.rstrip("/"), timeout=180) as http:
        for case in cases:
            result = run_case(http, case)
            if any(f.startswith("not tested") for f in result["failed"]):
                print(f"\nStopped at {case['id']}: the AI service is not answering "
                      f"({result['failed'][0]}).\nLater, run the same command with --resume.")
                break
            results.append(result)
            why = "; ".join(result["broken_rules"] + result["failed"])
            print(f"{'pass' if result['success'] else 'FAIL'}  {result['id']}: "
                  f"{result['first_message']}{f'  -> {why}' if why else ''}", flush=True)
            # Saved after every case. A few chosen cases should not replace the full results.
            if not args.only:
                saved.write_text(json.dumps(results, ensure_ascii=False, indent=1), "utf-8")
            time.sleep(args.pause)

    if results:
        text = report(results, args.url)
        print(f"\n{text}")
        if not args.only:
            (HERE / "results.md").write_text(text, "utf-8")


if __name__ == "__main__":
    main()
