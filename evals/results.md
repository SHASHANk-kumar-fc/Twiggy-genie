Run on 25 Dec 2026, 18:12 UTC against http://localhost:8001, with `gemini-3.5-flash-lite`.

| Measure | Result |
| --- | --- |
| Sample intents that succeeded | 40 of 40 |
| Sample intents asking for food that city does not sell (the right answer is to say so) | 10 |
| Our own longer chats that succeeded | 27 of 29 |
| Cases that broke a rule | 1 of 69 |
| Average tool calls per case | 2.8 |
| Time for one reply, median | 5.2 s |
| Time for one reply, 95% are faster than | 11.6 s |
| Average AI cost per case | $0.0071 |

| Failed case | First message | Why |
| --- | --- | --- |
| cancel | order me a masala dosa | the order should be CANCELLED |
| not-too-spicy | something not too spicy, you choose | the cart should hold one dish x 1 |
