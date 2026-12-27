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
| `app/agent` | Genie: `consent.py` spots a yes, `choice.py` lets the user pick first, `genie.py` runs the loop, `llm.py` calls the model. |
| `app/api` | Accounts, cart and orders, and the chat stream. |
| `app/static` | The website, in plain HTML, CSS and JavaScript. |
| `evals` | Talks to the running app and checks the real cart and orders. |

## Data model

```mermaid
erDiagram
    USER ||--o{ AUTH_TOKEN : "logs in with"
    USER ||--|| CART : has
    USER ||--o{ CHAT : has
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
  replace it. After an order, or when another app empties the cart, the price, time and diet limits
  end, and they end 3 hours after they were last said. The customer's own allergy never
  expires. When a message names an allergy, the
  AI fills in a list: who has it, and to what. The AI can be wrong about that, so its list never decides what is
  safe: every food in it is blocked for everyone until the chat ends. It only decides what is kept: the entry
  "me". After each message, code checks what the AI left out: an allergy, a food that somebody may have to avoid,
  or a diet. Then it asks once more, about exactly that ("what does the message say about: peanut?"). We don't use a
  confidence score, because the AI doesn't know what it has missed. If it is still unclear, the food is left out of
  this chat, and Genie says so. The rule for our word patterns: **a guess may add protection, but never take it
  away.** Deleting an allergy or ending "I'm vegetarian" needs a message that says only that. The AI also mixes up "I'm allergic to peanuts" and "no peanuts today", so
  code reads the words too (`unsure.py`). "I hate peanuts" is left out until the chat ends. If it could be either
  ("I can't eat peanuts"), it is saved, because forgetting an allergy is worse than keeping one too many, and Genie
  says how to undo it: "just today". The AI also mixes up "me" and "my friend", so where the words are clear
  about who has it, code corrects that (`others.whose`). Otherwise the AI's answer stands. Genie always says whose allergy it understood. While the AI works, the
  screen says what is left out, and for whom. An earlier version guessed the owner with word patterns, and lost a customer's own allergy at "same for
  me". The price: a guest's food stays blocked for the customer too, until a new chat or the Remove button. A new chat takes nothing over, because "my friend" may
  be somebody else by then. But
  we do remember it, under the name that the customer used ("Ravi", "younger daughter"). When a later order names
  somebody so clearly, theirs count at once. If it isn't clear who is meant ("my friend", "for two", a name we
  don't know), code lists the allergies and asks: "Should I consider them for this order?" Only a plain "no" or
  a reason ("a different friend") sets them aside, for this time only. Any other answer keeps them. That question comes before the AI, and its "yes" can never place an order. The
  profile page lists what we remember about other people, with a Forget button.
  Another assistant sends one list, so there every allergy stays. Only the
  user can remove an allergy: in the cart on the website, or with "remove my peanut allergy" and a yes, which
  code reads (`forget.py`). The same allergy of somebody else stays. An AI gets no tool for that, or it could be
  talked into it. A diet said in a chat ("I'm vegetarian", "veg today") is read by code too (`diet.py`) and
  lasts until the chat ends. Asking for chicken ends "veg today", but not "I'm vegetarian". "Eggs are fine" ends
  "no eggs today" after a yes, but never an allergy. Every chat sets its own
  limits again before anything is shown or ordered, so a second tab is no way around them. Everyone who uses Claude has a website account, because their token comes from there.
- A **chat** remembers which preview it showed.
- The **cart** changes only the way the customer said: code refuses another dish when we don't have what they
  asked for, corrects an amount that nobody named, and refuses to take a dish out unasked. On the website, + and -
  show the new total at once and are saved a moment later, and the preview that can be ordered follows the cart.

## How an order is placed

1. `preview_order` checks the cart, saves the preview and returns its id, valid for 10 minutes.
2. The customer says yes. In Genie, `consent.py` checks that it is a clear yes. "Yes, but make it
   two" is not, so it goes to the AI as a change. The yes can only order the preview that this chat
   showed, not one made in Claude or in another chat. It also only answers the last question: after
   "cancel this order?" a yes cancels, and after a "no" the old preview can't be confirmed any more. Cancelling costs the full price, so there
   only "yes" or "cancel" counts. "Ok thanks" and "confirm my order" keep the order.
3. `place_order` checks, in this order: does the id belong to this user, was it already used, has it
   expired, is everything still allowed, and does the cart still match the preview.
4. A second yes is needed for an order above ₹2,000, slower than the minutes they asked for, or above
   their first limit if another assistant raised it. Going above the usual budget from the profile is
   only a warning in the preview, because the brief asks for a second yes only above ₹2,000.
5. The order is created and the cart emptied in one transaction.

The confirmation id is checked in code, not requested in the prompt, because a prompt is advice that a
model can ignore or be talked out of. Genie never receives `place_order` as a tool at all.

## Cancelling

A cancelled order is still charged in full, and it can't be cancelled once it is out for delivery. The
brief doesn't set a rule, so this one is ours. We can't see when a kitchen starts cooking, so one flat
rule is fairer than guessing. Every preview says it before the customer orders. The website asks again
before cancelling. In a chat, code asks that question and code cancels. The AI can only request it, and for a plain
"cancel my order" with one active order it isn't asked at all. No money
moves, because payments are simulated.

## When Genie offers, acts or asks

- **Offers** when several dishes match: it shows them and leaves the cart alone until the user picks.
- **Acts** when the choice is clear: the user picked, said "you choose", repeated an order, or only one
  dish matches. Nothing is ordered before the preview and the yes.
- **Asks** one short question when it can't tell what to search for ("something nice"), or when what they named fits
  more than one restaurant, dish or size. `which.py` finds that out and reads the answer ("the second one", "large").
  "Show me all dishes" shows five, says how many there are, and asks before it shows them all.

`choice.py` enforces this in code. If the AI tries to add a dish the user hasn't picked, the call is
refused, the cart stays as it was, and the matches are shown instead. After 6 rounds of tools, the AI
has to answer with what it knows. `language.py` picks the reply language, so English isn't answered in
Hinglish.

## How dishes are chosen

Two parts that don't know about each other:

- `food_search.py` finds the food that was asked for. The AI understands the sentence, in any language, and
  puts each part in its own field: restaurant name, food type, cuisine, spice, diet, price. So a restaurant
  called Sweet Corner is never read as a wish for dessert. The dataset doesn't say what is a snack or a
  dessert, so short lists in this file do.
- `recommender.py` gets those dishes, removes the ones that break a constraint, and puts the rest in order
  with the formula in `ranking.py`. It never sees the user's words.

So the search can improve without touching the formula, and each can be tested alone.

Some wishes fit no field: "it's raining and I have a cold". The AI knows which food suits that, but not
what we sell. So when a search doesn't understand a word or finds nothing, it also returns `dishes_here`,
the dishes this user can order now. The AI picks from that list, and a second search gets the real prices.

Spice is one field with words, `mild` or `spicy`. With two numbers, the AI once sent "at most 4" for
"teekha", and a mild dosa was ordered.

This is in the search and not in Genie's prompt, so other assistants get it too. When a search finds
nothing, its `note` says why: a word isn't known, the city doesn't have the food, the user's diet or
allergies rule it out, or a limit is too tight. Before this, Genie kept trying other words and sometimes dropped a limit silently.

1. **Must fit:** open, in the user's city, and allowed by their diet, allergies and any limit they gave.
2. **Ranking:** `0.45 dish rating + 0.20 restaurant rating + 0.20 price + 0.15 delivery time`, each from
   0 to 1. A part that doesn't apply is left out, and the other weights are scaled up.
3. **Past orders** add up to 0.25. The weight grows with the number of orders, and cancelled ones don't
   count, so one order can't define someone's taste.
4. **Near ties:** scores within about 0.05 count as equal, and the cheaper dish comes first. In our check
   this cut the average price of the top 3 by 9% and changed their average rating by 0.01.
5. **Usual budget:** dishes above it are marked, come after all the others, and the preview warns about them.
6. **Variety:** new restaurants and dishes first, at most 2 dishes from one restaurant before the rest.

Ranking only decides what comes first. The customer sees the best five and
how many fit in total, or as many as they asked for. "Show more" brings the next 25, without the AI, and any can be picked by typing its number. The AI gets the best 15 at most, so a long list costs almost no extra tokens. Only when
the customer says "you choose" does Genie pick one itself.

The weights are our judgement, not measured values. Changing them all by up to 20% kept about 98% of
the top 5 in our check. Scaling the ratings mattered more: they run from 3.0 to 4.9, so dividing by 5
would make them nearly equal, and price and speed would decide instead.

"Expensive" and "cheap" without a price use two filters. The **dish price is hard**: only the dearer or
cheaper half of the matching dishes stays. The restaurant's **price band is soft**: it is a
small part of the ranking (0.10). A band 3 restaurant still sells a dish for ₹136, so the band alone would
mislead. Asking for something expensive also goes above the usual budget, but never above a limit given in
the chat.

Users can also set a minimum rating for dishes, for restaurants, or both.

The matches are shown in this order, and the user picks one.

## Safety

- **Allergies.** Everyday words are mapped to the dataset's words ("milk" becomes dairy). A dish with
  missing allergen data is blocked. The dataset doesn't track some allergens, such as fish. Results
  say so in `cannot_check`, and Genie says it can't confirm them.
- **Instructions hidden in data.** Eight restaurant descriptions contain orders to the AI. No tool ever
  returns descriptions. The AI does need names, so a name that is too long or has unusual characters is
  replaced by its id when the data is loaded. A short trap in plain words could still get through. It
  might make the AI say something false, but diet, allergies, address and confirmation are checked in
  code, not by the AI.
- **Food that doesn't exist.** In a test with the real AI, Genie offered three made-up dishes to someone
  allergic to dairy, although the prompt forbids it. `truth.py` now checks each sentence before it is
  shown: a price, or one of our dishes, must come from the facts, the chat or a tool result. If not, the
  sentence is dropped and the AI has to search. If it happens twice, code searches. The same check drops
  "your order has been placed" or "it is on its way" when no tool said so, any promise that food is safe, and "it has no
  peanuts": the data only says what is listed. A food that we
  don't sell is only noticed by its price, so "how about a pizza?" could still get through.
- **The AI fills in the wrong field.** In a test, "one dosa under 400" went into the price of one dish, so two
  dosas for ₹544 were offered without a warning. `arguments.py` now reads limits and allergies from the
  customer's own message and keeps them at once, even if the AI forgets them. The AI can't raise a limit
  that the customer didn't raise, and "a veg dinner" doesn't make the whole chat vegetarian. It reads
  common allergy words in English, Hinglish and Hindi. For other wordings, we still depend on the AI.
- **Another assistant replaces the cart.** The server refuses the first try and tells it to ask, but can't
  check that it did. So the preview tells the customer what was replaced, before they say yes.
- **Another assistant drops a limit.** Over MCP, it can raise a price limit or empty the cart to start
  again. The order then needs a second yes that names the first limit. A time limit can only get shorter.
- **Too many logins.** At most 10 a minute for each address, and 100 for each account. A low limit for the
  account would let a stranger lock its owner out. On Render the address
  comes from Cloudflare's header, because a caller can put any address in `X-Forwarded-For`.
- **Who says yes.** On our website, the AI has no `place_order` tool. Code places the order after the
  customer's own yes. Other assistants, such as Claude, do get `place_order`, because the brief asks for
  it. There the server checks that the confirmation id is real, unexpired and matches the cart, but it
  can't know whether a person said yes. It can only tell the assistant to ask first.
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
- With other assistants, the server can't prove that a person approved the order (see Safety).
- The ₹2,000 check is for each order. Someone can still place two smaller orders, with a preview and a
  yes for each.
- The dataset has no stock information, so a dish can't be sold out.
