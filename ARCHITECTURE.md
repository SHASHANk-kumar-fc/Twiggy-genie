# Architecture

One rule shapes everything: **the AI suggests, the code decides.** The AI understands the customer
and picks tools. Code checks allergies and money, and code places the order.

## Diagram

```mermaid
flowchart TD
    W[Website] -->|REST| API[API routes]
    W -->|chat message| Y{Clear yes to a preview?}
    Y -->|yes: code orders| T
    Y -->|no| G[Genie, the AI loop]
    G <-->|prompt, tools| L[OpenAI or Gemini]
    G -->|every tool except place_order| T[8 MCP tools]
    C[Claude, Cursor, Inspector] -->|/mcp, bearer token| T
    T --> S[Services: rules, catalog, cart, orders]
    API --> S
    S --> D[(Postgres)]
```

Everything runs in one FastAPI app. The website, MCP clients and Genie all reach the same service
functions, so a rule can't be missing from one of them.

| Folder | What it does |
| --- | --- |
| `app/services` | All business logic. `rules.py` holds every food rule. |
| `app/mcp_server.py` | The 8 tools. Each is a few lines that call a service. |
| `app/agent` | Genie: `consent.py` spots a yes, `genie.py` runs the loop, `llm.py` calls the model. |
| `app/api` | Accounts, cart and orders, and the chat stream. |
| `app/static` | The website, in plain HTML, CSS and JavaScript. |
| `evals` | Talks to the running app and checks the real cart and orders. |

## Data model

```mermaid
erDiagram
    USER ||--o{ AUTH_TOKEN : "logs in with"
    USER ||--|| CART : has
    USER ||--o| CONVERSATION : has
    USER ||--o{ PREVIEW : sees
    USER ||--o{ ORDER : places
    RESTAURANT ||--o{ DISH : serves
    CART ||--o{ CART_ITEM : holds
    DISH ||--o{ CART_ITEM : "is in"
    PREVIEW ||--o| ORDER : "becomes at most one"
```

- A **preview** stores exactly what the customer saw: dishes, prices, total, address and limits. Its
  id is the confirmation id.
- An **order** has a unique `confirmation_id`, so the database itself refuses a second order.
- The **cart** also holds limits said in chat ("no dairy today"). They add to the profile and never
  replace it.

## How an order is placed

1. `preview_order` checks the cart, saves the preview and returns its id, valid for 10 minutes.
2. The customer says yes. In Genie, `consent.py` checks that it is a clear yes. "Yes, but make it
   two" is not, so it goes to the AI as a change.
3. `place_order` checks, in this order: does the id belong to this user, was it already used, has it
   expired, is everything still allowed, and does the cart still match the preview.
4. An order above ₹2,000, above the customer's budget, or from another city needs a second yes.
5. The order is created and the cart emptied in one transaction.

The confirmation id is checked in code, not requested in the prompt, because a prompt is advice that a
model can ignore or be talked out of. Genie never receives `place_order` as a tool at all.

## When Genie asks and when it acts

The prompt says to act when the request is enough to find a good dish, and to ask one short question
when it isn't ("something nice"). A wrong guess costs little, because nothing is ordered before the
preview and the yes.

## Safety

- **Allergies.** Everyday words are mapped to the dataset's words ("milk" becomes dairy). A dish with
  missing allergen data is blocked. The dataset doesn't track some allergens, such as fish. Results
  say so in `cannot_check`, and Genie says it can't confirm them.
- **Instructions hidden in data.** Some restaurant descriptions contain orders to the AI. No tool ever
  returns descriptions. If one got through another way, the AI still couldn't place an order.
- **Users.** The user always comes from the token, never from a tool argument. Another user's order is
  reported as not found. Tokens are stored only as hashes.

## Choices and what they cost

| Choice | Why | Cost |
| --- | --- | --- |
| One app instead of several services | Simple to run and to reason about | Chat and API can't scale separately |
| Genie calls the MCP tools inside the app, not over the network | Same checks, no extra delay | Doesn't exercise the network path, so tests cover `/mcp` separately |
| Our own loop instead of an agent framework | About 200 readable lines | We handle retries and streaming ourselves |
| A word list to spot a yes | Predictable and free | An unusual yes is treated as a normal message, so the customer may have to repeat it |
| Order status is worked out from the time | A restart can't lose an order | Only simulates a delivery |
| Straight-line distance for delivery time | No paid map service | Ignores roads and traffic |
| No delivery fee | The brief doesn't mention one | The total is only the dish prices |
| Rate limits kept in memory | No extra service | They reset on restart and assume one server |

## Known limits

- Restaurants use the dataset's `is_open` value, not the current time.
- One cart holds food from one restaurant.
- The dataset has no stock information, so a dish can't be sold out.
