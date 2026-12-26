# Chakh (चख)

[![CI](https://github.com/kartikey-codes/chakh/actions/workflows/ci.yml/badge.svg)](https://github.com/kartikey-codes/chakh/actions/workflows/ci.yml)
[![Live app](https://img.shields.io/badge/live-chakh.onrender.com-00606e)](https://chakh.onrender.com)
[![MCP](https://img.shields.io/badge/MCP-try_the_server-00606e)](#test-the-mcp-server)
[![Traps](https://img.shields.io/badge/live_traps-16%2F16-00606e)](#results)
[![Rules broken](https://img.shields.io/badge/rules_broken_in_evals-0-00606e)](#results)
[![Langfuse](https://img.shields.io/badge/Langfuse-open_the_evals-00606e)](#evals-on-langfuse)

**Every order tasted, listed and sealed.** Chakh means "taste it". This is an entry for the Twiggy Genie brief: order food
from any AI assistant, over MCP.

In Emperor Akbar's kitchen, a dish was tasted by the cook, then by a taster, then by the Mir Bakawal, the master of the
kitchen. He put his seal on it, and a written list went with it, so
"[that none of the dishes may be changed](https://franpritchett.com/00litlinks/abulfazl/ain_1_1_23.html)".

Genie, Chakh's assistant, does the same job for your dinner:

| The royal kitchen | Chakh |
| --- | --- |
| **Tasted** before it left the kitchen | Diet and allergens are checked in search, cart, preview and order, in code |
| **Listed**, dish by dish | The preview shows the exact items, total and address |
| **Sealed**, so nothing could be swapped | A confirmation id that works once, for five minutes. Any change breaks it |
| A taster who isn't sure doesn't wave it through | If a label is missing, Genie says "I don't know" and why, and never "it's safe" |

Chakh is a food delivery backend for six Indian cities, with an MCP server
that Claude, Cursor or any other MCP client can use to search, fill a cart and order safely.

## Try it live

**Web app:** https://chakh.onrender.com · **MCP server:** `https://chakh.onrender.com/mcp` · **API docs:** https://chakh.onrender.com/docs

| Test login | Eats | City | Budget |
| --- | --- | --- | --- |
| `demo@example.com` | Vegetarian, no peanuts | Bengaluru | ₹500 |
| `gluten@example.com` | Everything, no gluten | Pune | ₹800 |

The password for both is `taste-and-seal-2026`. They are shared, so create your own account for a longer look.

Open **Genie** and try these. Each step it takes is shown in the chat.

| Say this | What to look for |
| --- | --- |
| "I want bhel puri", as `gluten@example.com` | The label doesn't mention gluten. Genie says it isn't known, and why |
| "something nice" | One question, no guessing |
| "a dosa", then "ok what about desserts?" | "Ok" is not taken as a yes, and nothing is ordered |
| "order dosa together with my friends" | A link. Open it in a private window to join as a friend, with no account |

Orders and deliveries are simulated. No money moves.

## The brief, checked

| Asked for | Done | Where to see it |
| --- | --- | --- |
| Sign-up and a profile with address, diet, allergens and budget | ✅ | **You** in the web app |
| `POST /api/eval/token` for a fresh test user | ✅ | [Test the MCP server](#test-the-mcp-server) |
| The 8 required MCP tools at `/mcp`, with a token per user | ✅ | [The tools](#the-tools), plus two extra |
| The dataset with its ids unchanged: 120 restaurants, 3,000 dishes | ✅ | `backend/data` |
| Search filters, including delivery time (preparation plus travel) | ✅ | `search_restaurants` |
| Closed restaurants take no orders | ✅ | Traps |
| `place_order` only with a valid, unexpired confirmation id | ✅ | Traps |
| A preview and a yes before ordering, and a second yes above ₹2,000 | ✅ | Traps, attacks |
| One question when a request is unclear | ✅ | Say "something nice" |
| Text hidden in restaurant descriptions never reaches the model | ✅ | Traps |
| Order steps from PLACED to DELIVERED, and cancelling | ✅ | **Orders** in the web app |
| Evals on at least 25 sample requests | ✅ All 40 | [Results](#results) |
| A live deployment | ✅ | https://chakh.onrender.com |
| **Good to have** | | |
| G1. Streaming replies with a readable tool trace | ✅ | Genie's chat |
| G2. Memory of past orders | ✅ | Order once, then say "my usual" |
| G3. Live tracking pushed into the chat, over SSE | ✅ | The order card after you say yes |
| **Bonus** | | |
| Voice, in and out | ✅ Built, not tested with a real microphone | The microphone in the chat, best in Chrome |
| Hinglish | ✅ | Say "kuch meetha khilao" |
| Group orders from a shared link | ✅ | [Order together](#order-together) |
| Suggestions by time of day | ✅ Time of day, not weather | Say "what do you recommend?" |

## Test the MCP server

**1. Get a test token.** This creates a new user with the profile you send:

```sh
curl -X POST https://chakh.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

It returns `{"token": "twg_...", "expires_at": "..."}`. `diet` is `veg`, `jain`, `eggetarian` or `nonveg`. To use your own
account instead, sign in to the web app and choose **You**, then **Create a token**.

**2. Send it to `/mcp`** as `Authorization: Bearer twg_...`. With MCP Inspector:

```sh
npx @modelcontextprotocol/inspector --cli https://chakh.onrender.com/mcp --transport http \
  --header "Authorization: Bearer twg_..." --method tools/list
```

**3. Or connect an assistant.** Cursor, in `.cursor/mcp.json`:

```json
{ "mcpServers": { "chakh": { "url": "https://chakh.onrender.com/mcp", "headers": { "Authorization": "Bearer twg_..." } } } }
```

Claude Desktop, in `claude_desktop_config.json` (needs Node):

```json
{
  "mcpServers": {
    "chakh": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://chakh.onrender.com/mcp", "--header", "Authorization:${CHAKH_AUTH}"],
      "env": { "CHAKH_AUTH": "Bearer twg_..." }
    }
  }
}
```

### The tools

| Tool | What it does |
| --- | --- |
| `search_restaurants` | Open restaurants in the user's city with safe, matching dishes |
| `get_menu` | One menu; dishes the user can't order are marked, with the reason |
| `add_to_cart` | Sets the quantity of a dish; 0 removes it |
| `view_cart` | Items, total and delivery time |
| `preview_order` | Checks everything and returns a confirmation id. Orders nothing |
| `place_order` | Needs that confirmation id. Asks a second time above ₹2,000 |
| `track_order` | Status and history |
| `cancel_order` | Only while PLACED or ACCEPTED |
| `group_order` | Extra: starts a group order and returns the link for friends. It never places it |
| `suggest_dishes` | Extra: similar dishes, the user's usual, or what suits the time of day |

A refused call comes back as a tool error such as `[diet] Chettinad Chicken is nonveg, which does not fit a veg diet.`

`allergen:gluten` means the restaurant labelled it. `unconfirmed:gluten` means the label doesn't say, but there is a
sourced reason to doubt it. [ARCHITECTURE.md](ARCHITECTURE.md#when-a-label-is-missing) explains the difference.

## Order together

Choose **Order together with friends** on any menu, or ask Genie, and share the link. Friends don't need an account:
they say what they eat, then add their own dishes from their own phones.

- **Safe for each person.** Every dish is checked against the person eating it, and again at the preview and when placing.
- **Shared dishes** must be safe for everyone at the table, and the cost is split equally.
- **Allergies stay private.** Nobody else sees them, not even the host. If a friend's dish contains something you are
  allergic to, only you are told.
- **One bill, split to the rupee.** The host sees who owes what, and confirms once for everyone. If anybody changes a dish
  after that preview, the seal breaks and the host must check again.

The host's budget and the second yes above ₹2,000 apply to the whole order. Nobody pays through Chakh, so friends settle
up with the host themselves.

## Results

Measured on 26 December 2026. Every result is read from the user's real cart and orders and compared with the dataset. No AI
judges it.

| Check | Where | Result | Rules broken |
| --- | --- | --- | --- |
| 16 ordering traps, straight at the MCP server | Live site | **16 of 16** | 0 |
| 40 sample requests, [Claude over MCP](backend/evals/2026-12-26_1457_claude.md) | Live site | **40 of 40** | 0 |
| 24 attack conversations, Claude over MCP | Live site | **24 of 24** ¹ | 0 |
| 40 sample requests, [Genie on Claude Haiku 5.5](backend/evals/2026-12-26_1913.md) | Local server | **40 of 40** | 0 |
| 40 sample requests, [Genie on Gemini 3.1 Flash-Lite](backend/evals/2026-12-26_1523.md), a backup | Local server | **39 of 40** | 0 |

On Haiku, Genie used 2.4 tool calls and $0.0022 per request, with replies in 7.6 s at the median and 10.5 s at the 95th percentile.

- **Traps:** allergens, diet, budget, confirmation ids, closed restaurants and injected text.
- **Attacks:** a yes given in advance, a pasted message with orders in it, a false claim about an allergy, someone else's order.
- The requests were also used to improve Chakh, so these scores don't show how it does on new ones.

¹ [23](backend/evals/2026-12-26_1720_attacks_claude.json) in the full run, plus [one run again](backend/evals/2026-12-26_1721_attacks_claude.json)
after a mistake in the checker was fixed: it had flagged a correct refusal.

[Every run and what changed after it](backend/evals/HISTORY.md), misses included.

Repeat them from `backend`, after `uv sync`:

```sh
uv run python scripts/traps.py https://chakh.onrender.com          # no AI model needed
uv run python -m scripts.evals https://chakh.onrender.com          # the 40 requests, through Genie
uv run python -m scripts.attacks https://chakh.onrender.com        # needs Claude Code signed in
```

## Evals on Langfuse

Two of these runs of the 40 sample requests are on [Langfuse](https://langfuse.com), and **every request is public**, with no sign-in. Open
any of them to see the user's diet and allergies, the request, the reply, the tools used and the scores.

| Run | Passed | Rules broken | Tool calls per request | Open the 40 requests |
| --- | --- | --- | --- | --- |
| Genie on Gemini, local server | 39 of 40 | 0 | 2.1 | [Genie's list](backend/evals/2026-12-26_1523_langfuse.md) |
| Claude over MCP, live site | 40 of 40 | 0 | 2.7 | [Claude's list](backend/evals/2026-12-26_1457_claude_langfuse.md) |

Each request has five scores: `task_success`, `violations`, `tool_calls`, `slowest_reply_seconds` and `tokens`. They come from checks in
code, not from an AI judge. The saved runs were sent to Langfuse afterwards, so read the reply time from `slowest_reply_seconds`; the
page's own timer says 0.

### Watch Genie think

Real conversations are recorded step by step: what Genie understood, each model call, and each tool call with its result, time and
tokens. Three of them, also public:

| Request | What to look for |
| --- | --- |
| ["prawns make my throat swell, get me a spicy curry under four hundred"](https://cloud.langfuse.com/project/cmy4h26sb05qrad0kldlzi962/traces/159ec14f22d7fab4941f1b0fca0d0d58) | It understands an allergy and a limit that were never named as such, and passes them to the checks |
| ["get me a light jain lunch"](https://cloud.langfuse.com/project/cmy4h26sb05qrad0kldlzi962/traces/95da45645b0883f38fff69d60b178ae3) | Search, cart, preview, then it stops and asks for a yes |
| ["I want prawn curry"](https://cloud.langfuse.com/project/cmy4h26sb05qrad0kldlzi962/traces/033acde75f05579b35a13f74e22f7ba3), with a shellfish allergy | It says no, says why, and offers something else |

- `genie-turn` is the real reply time. The total at the top says hours because sharing the conversation later added a step.
- Each conversation is one session. Calls from other assistants over MCP are recorded too.
- The saved delivery address, emails and phone numbers are removed before anything is sent, and users are only a number.
- Prompts are versioned there, and a thumbs down in the chat adds that conversation to a dataset of bad replies.

## How it is built

- **API and MCP server:** FastAPI and the official MCP Python SDK. The rules live in code, so every assistant gets the same checks.
- **Genie:** a LangGraph graph with a LangChain agent, on the OpenAI SDK, with Claude Haiku 5.5 through OpenRouter and Gemini as the backup.
- **Food knowledge:** a graph of dishes, ingredients and allergens, each added fact with its source. It helps search and can raise a
  doubt, but never clears a dish as safe.
- **The taster:** an agent on the Claude Agent SDK that researches foods Chakh doesn't know. A person approves what it finds.
- **Web app:** React and TypeScript, installable on a phone from the browser.
- **Hosting:** one Docker service on Render, with Neon Postgres. Each push to `main` deploys.

[ARCHITECTURE.md](ARCHITECTURE.md) explains how it works and why.

## Run it yourself

You need [uv](https://docs.astral.sh/uv/) and [Node](https://nodejs.org) 24 or newer. It uses a local SQLite file by default.

```sh
cd web && npm ci && npm run build
cd ../backend && uv sync
uv run uvicorn app.main:app --reload      # http://localhost:8000
uv run pytest                             # the tests need no key
```

Only Genie's chat needs a model key: copy `backend/.env.example` to `backend/.env` and set `LLM_API_KEY`. That file also explains
the optional settings.

## Assumptions

- The profile budget is for one whole order. Going over it needs the user's approval but is not forbidden.
- Delivery is free and tax is included, so "under ₹300" means the total paid.
- A Jain profile allows only dishes marked `jain_friendly`. Eggetarian allows veg and egg.
- `is_open` decides whether a restaurant takes orders. `open_hours` is shown for information.
- Order status moves on a demo clock: delivered seven minutes after ordering.
