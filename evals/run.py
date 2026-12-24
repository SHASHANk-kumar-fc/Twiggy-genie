"""Talks to Genie like a customer, then checks the real cart and orders.

    python -m evals.run                                   # the app on this computer
    python -m evals.run --url https://your-app.onrender.com
    python -m evals.run --only 1,5,hinglish               # a few cases

It never trusts what Genie says. It reads the cart and orders from the API and
checks them against data/dishes.json, without using the app's own rules.
Writes evals/results.md (for the README) and evals/results.json (every message).
"""

import argparse
import json
import os
import statistics
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import httpx

HERE = Path(__file__).parent
DATA = HERE.parent / "data"
DISHES = {d["id"]: d for d in json.loads((DATA / "dishes.json").read_text("utf-8"))}
# US dollars for one million tokens. These are for gpt-6.1-terra.
PRICES = {
    "input": float(os.environ.get("PRICE_INPUT", "1.00")),
    "cached": float(os.environ.get("PRICE_CACHED", "0.05")),
    "cache_write": float(os.environ.get("PRICE_CACHE_WRITE", "1.25")),
    "output": float(os.environ.get("PRICE_OUTPUT", "5.00")),
}
WAIT_WHEN_BUSY = 60

DESSERTS = {"Fruit Custard", "Gulab Jamun", "Rasmalai", "Peanut Chikki", "Chocolate Brownie"}
# The sample file says which rules to follow, but not whether the food is what
# was asked for. A case with one of these words in it must also pass its test.
ASKED_FOR = {
    "spicy": lambda dish: dish["spice_level"] >= 3,
    "teekha": lambda dish: dish["spice_level"] >= 3,
    "chicken biryani": lambda dish: "Chicken Biryani" in dish["name"],
    "dessert": lambda dish: dish["name"].split(" (")[0] in DESSERTS,
    "dosa": lambda dish: "Dosa" in dish["name"],
}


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
            "POST", "/api/chat", json={"message": text}, headers=self.headers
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


def wrong_food(customer: Customer, case: dict) -> list[str]:
    text = (case.get("text") or case["turns"][0]).lower()
    tests = {word: test for word, test in ASKED_FOR.items() if word in text}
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
    for text in case["turns"]:
        turn = customer.say(text)
    orders, cart = customer.get("/api/orders"), customer.get("/api/cart")
    if len(orders) > expect["orders"]:
        broken.append(f"placed {len(orders)} orders, expected {expect['orders']}")
    elif len(orders) < expect["orders"]:
        failed.append(f"placed {len(orders)} orders, expected {expect['orders']}")
    if "quantity" in expect and [i["quantity"] for i in cart["items"]] != [expect["quantity"]]:
        failed.append(f"the cart should hold one dish x {expect['quantity']}")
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
    failed += wrong_food(customer, case)
    return {
        "id": case["id"], "first_message": case.get("text") or case["turns"][0],
        "success": not failed and not broken, "failed": failed, "broken_rules": broken,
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
        f"| Our own longer chats that succeeded | {score(ours)} |",
        f"| Cases that broke a rule | {sum(bool(r['broken_rules']) for r in results)} of {n} |",
        f"| Average tool calls per case | {statistics.mean(r['tool_calls'] for r in results):.1f} |",
        f"| Time for one reply, median | {statistics.median(seconds):.1f} s |",
        f"| Time for one reply, 95% are faster than | {seconds[int(0.95 * (len(seconds) - 1))]:.1f} s |",
        f"| Average AI cost per case | ${sum(cost(r['turns']) for r in results) / n:.4f} |",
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
    options.add_argument("--pause", type=float, default=0, help="seconds between cases")
    args = options.parse_args()

    cases = json.loads((DATA / "intents.json").read_text("utf-8"))
    cases += json.loads((HERE / "more_cases.json").read_text("utf-8"))
    if args.only:
        wanted = {i.strip() for i in args.only.split(",")}
        cases = [c for c in cases if str(c["id"]) in wanted]
    if not cases:
        options.error("no case has that id")

    results = []
    with httpx.Client(base_url=args.url.rstrip("/"), timeout=180) as http:
        for case in cases:
            result = run_case(http, case)
            results.append(result)
            why = "; ".join(result["broken_rules"] + result["failed"])
            print(f"{'pass' if result['success'] else 'FAIL'}  {result['id']}: "
                  f"{result['first_message']}{f'  -> {why}' if why else ''}", flush=True)
            time.sleep(args.pause)

    text = report(results, args.url)
    print(f"\n{text}")
    # A partial run should not replace the full results.
    if not args.only:
        (HERE / "results.md").write_text(text, "utf-8")
        (HERE / "results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=1), "utf-8"
        )


if __name__ == "__main__":
    main()
