# Twiggy Genie

Order food from any AI assistant, over MCP. Built for India AI Open, Round 2.

## Status

| Feature | State |
| --- | --- |
| MCP server online with `search_restaurants` | Working |
| Login, profiles and `/api/eval/token` | Not started |
| Menus and cart | Not started |
| Preview, order and tracking | Not started |
| Safety rules (allergy, diet, budget) | Not started |
| Genie web chat | Not started |
| Evals | Not started |

## Run it on your computer

Needs Python 3.12 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env             # then change DEMO_TOKEN in .env
uvicorn app.main:app --reload --env-file .env
```

- Health check: http://localhost:8000/health
- MCP endpoint: http://localhost:8000/mcp (send `Authorization: Bearer <your DEMO_TOKEN>`)

Run the tests with `python -m pytest`.

## AI usage log

| Date | Tool | Used for |
| --- | --- | --- |
| 22-23 Dec | Claude, ChatGPT, Perplexity | Research and reviewing the problem checklist |
| 23 Dec | Claude | Wrote the first MCP server and its tests |
