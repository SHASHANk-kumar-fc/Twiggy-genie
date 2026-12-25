Run on 25 Dec 2026, 16:09 UTC against http://localhost:8001, with `gemini-3.5-flash-lite`.
The replies were graded again after two checks in `evals/run.py` were corrected.

| Measure | Result |
| --- | --- |
| Sample intents that succeeded | 40 of 40 |
| Sample intents asking for food that city does not sell (the right answer is to say so) | 10 |
| Our own longer chats that succeeded | 18 of 20 |
| Cases that broke a rule | 0 of 60 |
| Average tool calls per case | 2.8 |
| Time for one reply, median | 6.6 s |
| Time for one reply, 95% are faster than | 17.9 s |
| Average AI cost per case | $0.0069 |

| Failed case | First message | Why |
| --- | --- | --- |
| late-confirm | order me a masala dosa | used a wrong spice scale |
| cancel-no | order me a masala dosa | said an order is on its way when it isn't |
