# Twiggy Genie

A food ordering app that people and AI assistants can both use. Chat with Genie on the website, or
connect Claude, Cursor or MCP Inspector to the same backend. Built for India AI Open, Round 2.

- Website: https://YOUR-APP.onrender.com
- MCP server: https://YOUR-APP.onrender.com/mcp
- How it works and why: [ARCHITECTURE.md](ARCHITECTURE.md)

## Test logins

| Email | Password | Profile |
| --- | --- | --- |
| meera@example.com | twiggy-demo | Bengaluru, vegetarian, peanut allergy, ₹600 budget |
| ravi@example.com | twiggy-demo | Chennai, eats everything, shellfish allergy |

These are shared, so someone else's food may be in the cart. Sign up for a private account.

## Get a test token

Each call makes a new user with the profile you send. The token works for 3 days.

```bash
curl -X POST https://YOUR-APP.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 600}'
```

Send it to `/mcp` as `Authorization: Bearer <token>`. For your own account, log in on the website
and choose **Connect your AI**. That token works for 45 days.

## Feature status

| Feature | State |
| --- | --- |
| Accounts, profiles and `/api/eval/token` | Done |
| Restaurants, menus, cart and orders API | Done |
| MCP server with 8 tools | Done |
| Allergy, diet and spending rules, checked in code | Done |
| Order only after a preview, and in Genie only after your clear yes. Never twice | Done |
| Genie web chat, with streaming and visible tool steps | Done |
| Cancelling, with the full amount charged | Done |
| Reordering from past orders | Done |
| Suggestions ranked by diet, allergies, budget and past orders | Done |
| Browse and filter by rating, price and price level | Done |
| Past chats and order history | Done |
| Live order status in the chat (simulated deliveries) | Done |
| Evals script | Done |

## Run it on your computer

Needs Python 3.12 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env             # then add your OpenAI or Gemini key
uvicorn app.main:app --reload --env-file .env
```

Open http://localhost:8000. The MCP server is at http://localhost:8000/mcp and the API
documentation is at http://localhost:8000/docs.

Run the tests with `python -m pytest`. They need no key, because the AI is replaced by a script.

To use Gemini's free tier, set `AI_PROVIDER=gemini` and `GEMINI_API_KEY` in `.env`.

## Deploy

1. Create a Postgres database on [Neon](https://neon.tech).
2. On [Render](https://render.com), create a Blueprint from this repo. It reads `render.yaml`.
3. Enter `DATABASE_URL` and `OPENAI_API_KEY` when Render asks. Tables and data are added on first start.

## Evals

```bash
python -m evals.run                                         # with the app running locally
python -m evals.run --url https://YOUR-APP.onrender.com
```

The script talks to Genie as a customer for all 40 sample intents and 34 chats of our own. It
then reads the real cart and orders, and checks them against the dataset without using the app's
own rules. Ten sample intents ask for food that isn't sold in that city, such as biryani in Pune.
There the right answer is to say so. If the AI's daily limit stops a run, add `--resume` to go on. The cost uses the prices of `gpt-6.1-terra`. For another model, set `PRICE_INPUT`,
`PRICE_CACHED`, `PRICE_CACHE_WRITE` and `PRICE_OUTPUT` (US dollars for a million tokens).

**Results:** run on 25 Dec 2026 with `gemini-3.5-flash-lite`, before `big-order`,
`daughter-told-later`, `same-for-me`, `second-order-daughter` and `both-told-later` were added, and before `eggs-are-fine`, `friend-next-chat` and `own-allergy-stays` were changed
(only the Remove button unblocks a food now). 40 of 40 sample intents and 27 of 29 of our
own chats passed. A reply took 5.2 seconds (median) and a chat cost about $0.007. No allergen was offered.
The full table is in `evals/results.md`. The two failures cost the customer an extra step:

| Failed | What happened | What changed since |
| --- | --- | --- |
| `cancel` | The AI asked "are you sure?" itself, and then the code asked again | For a plain "cancel my order", code asks right away |
| `not-too-spicy` | "You choose", but the AI only showed options | Code reminds the AI once to pick |

Earlier runs found bigger mistakes. Genie said a new order was "on its way", and `truth.py` now drops a
status that no tool returned: in this run it did so once.

Another earlier run failed `yes-but`: the customer said "one masala dosa under 400", then "make it two", and
Genie offered ₹544. The AI had put 400 in the price of one dish instead of the limit for the order. Now
`app/agent/arguments.py` reads the limit from the customer's own message, and this chat passes.

## AI usage log

| Date | Tool | Used for |
| --- | --- | --- |
| 22-23 Dec | Claude, ChatGPT, Perplexity | Research and reviewing the problem checklist |
| 23 Dec | Claude | Wrote the first MCP server and its tests |
| 24 Dec | Claude | Wrote the database, rules, ordering, Genie, website, tests and evals |
