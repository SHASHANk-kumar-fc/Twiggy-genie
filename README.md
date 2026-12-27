# Twiggy Genie

A food ordering app that people and AI assistants can both use. Chat with Genie on the website, or
connect Claude, Cursor or MCP Inspector to the same backend. Built for India AI Open, Round 2.

- Website: https://twiggy-genie-kjnb.onrender.com
- MCP server: https://twiggy-genie-kjnb.onrender.com/mcp
- The free server sleeps when nobody uses it, so the first page can take about a minute to open.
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
curl -X POST https://twiggy-genie-kjnb.onrender.com/api/eval/token \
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
| Asks which restaurant, dish or size you mean when several fit | Done |
| Group orders: remembers other people's allergies, and asks before using them again | Done |
| Browse and filter by rating, price and price level. The filters count in the chat too | Done |
| Past chats and order history | Done |
| Live order status in the chat (simulated deliveries) | Done |
| Evals script | Done |
| **Bonus: Hinglish**, and Hindi in its own script | Done |

## Bonus: Hinglish

Write to Genie the way you would write to a friend, and it answers in the same language. There is nothing to
switch on. Try these one after another:

| You write | Genie |
| --- | --- |
| `kuch teekha khana hai 300 ke andar, mujhe doodh se allergy hai` | Shows spicy dishes up to ₹300 without dairy, and saves the allergy |
| `aur dikhao` | Shows more of the list |
| `pehla wala add karo` | Adds the first dish and shows the preview |
| `haan kar do` | Places the order |

- **The rules work in Hinglish too.** The AI understands the sentence, but code reads the common words for
  allergies ("doodh se allergy"), prices ("300 ke andar") and a yes or no ("haan kar do", "rehne do"). So an order
  still needs a clear yes, and two of them above ₹2,000.
- **Genie's fixed lines are translated**, such as the question before an order, in `app/agent/phrases.py`.
- **The newest message decides the language** (`app/agent/language.py`), so you can switch at any time.
- **Hindi** works the same way: `कुछ मीठा चाहिए 200 के अंदर`.
- **Tested:** the chats `hinglish` and `hindi` in `evals/more_cases.json` passed with the real AI.

Dish names, some error messages and the buttons on the website stay in English. Unusual spellings depend on the AI.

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
3. Enter `DATABASE_URL` and `GEMINI_API_KEY` when Render asks. Tables and data are added on first start.

To use OpenAI instead, set `AI_PROVIDER` to `openai` in `render.yaml` and add `OPENAI_API_KEY` on Render.

## Evals

```bash
python -m evals.run                                         # with the app running locally
python -m evals.run --url https://twiggy-genie-kjnb.onrender.com
```

The script talks to Genie as a customer for all 40 sample intents and 44 chats of our own. It
then reads the real cart and orders, and checks them against the dataset without using the app's
own rules. Ten sample intents ask for food that isn't sold in that city, such as biryani in Pune.
There the right answer is to say so. If the AI's daily limit stops a run, add `--resume` to go on. The cost is worked
out for the model in your `.env`. For a model that the script doesn't know, set `PRICE_INPUT`, `PRICE_CACHED`,
`PRICE_CACHE_WRITE` and `PRICE_OUTPUT` (US dollars for a million tokens).

**Results:** run on 27 Dec 2026 (09:30 UTC) with `gemini-3.5-flash-lite`: 40 of 40 sample intents and 44 of 44 of
our own chats passed, and none of the 84 broke a rule. A chat used 2.9 tool calls on average, a reply took 5.1
seconds (median), and a chat would cost $0.0066 at the paid price. The full table is in `evals/results.md`, and every
message and tool call is in `evals/results.json`.

We changed the code after that run, and haven't repeated it with the real AI, because it takes about 390 calls and the
free tier has 500 a day. Instead, we played the saved AI replies of that run against the final code: 83 of 84 passed. The other one,
`unusual-allergy`, needs an answer from the AI that the recording doesn't have. We also sent 59 difficult
messages through the website with the real AI, and fixed most of what went wrong. Two that remain: "why not" counts as a
no, and a guest's allergy still counts after "this order is only for me".

Reading the chats of an earlier run showed two things that the script can't see. In one, our "say yes" line came twice. In
eight, Genie said "dairy-free" or "gluten-free", although we only know what is listed. Code now corrects both.

Earlier runs found bigger mistakes. Genie said a new order was "on its way", and `truth.py` now drops a
status that no tool returned.

Another earlier run failed `yes-but`: the customer said "one masala dosa under 400", then "make it two", and
Genie offered ₹544. The AI had put 400 in the price of one dish instead of the limit for the order. Now
`app/agent/arguments.py` reads the limit from the customer's own message, and this chat passes.

## AI usage log

| Date | Tool | Used for |
| --- | --- | --- |
| 22-23 Dec | Claude, ChatGPT, Perplexity | Research and reviewing the problem checklist |
| 23 Dec | Claude | Wrote the first MCP server and its tests |
| 24 Dec | Claude | Wrote the database, rules, ordering, Genie, website, tests and evals |
| 25 Dec | Claude, other AI chats | Reviewed Genie by trying to break it. Claude fixed what they found, with a test for each |
| 25-27 Dec | Gemini 3.5 Flash-Lite | Runs Genie itself, also in the live eval runs |
| 26 Dec | Claude, other AI chats | Discussed whose allergy counts in a group order. Claude wrote it, the "show more" list and their tests |
| 27 Dec | Claude | Fixed what live testing found, with tests: adding dishes, "which one?", filters and long lists. Ran a list of 200 difficult messages, and updated these documents |
