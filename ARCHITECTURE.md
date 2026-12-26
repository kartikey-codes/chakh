# Architecture

```mermaid
flowchart LR
  A[Claude, Cursor, Inspector] -->|bearer token| M["/mcp: tools"]
  G["genie.py: Genie, a LangGraph agent"] --> M
  W["Web app"] -->|cookie| R["/api: REST"]
  W -->|/api/chat| G
  G --> L[llm.py: any OpenAI-style model]
  M --> S[catalog.py and ordering.py]
  R --> S
  S --> P[rules.py: guardrails]
  S --> D[(Postgres)]
```

It is one FastAPI service. The REST API and the MCP tools are thin layers over the same functions, so no entry point
can skip a rule.

| File in `backend/app` | Job |
| --- | --- |
| `rules.py` | Guardrails: diet, allergens, spending limit. Exact checks, no AI |
| `catalog.py` | Search, menus, delivery time |
| `ordering.py` | Cart, preview, order, cancel, status. The only file that creates orders |
| `groups.py`, `group_api.py` | Group orders: who is at the table, what each may eat, and the split |
| `knowledge.py` | The food graph: every fact the guardrails, search and suggestions use, kept in the database |
| `graph.py` | Suggestions, by walking that graph |
| `tracing.py` | Records every chat, tool call and order in Langfuse, with private details hidden |
| `accounts.py` | Sign-up, login, tokens |
| `mcp_server.py`, `api.py` | The two entry points |
| `genie.py`, `agent.py` | Genie's graph, and the exact decisions it relies on, such as what counts as a yes |
| `model.py`, `llm.py` | Our model as a LangChain model, and the connection with its backups, on the OpenAI SDK |
| `prompts.py` | Which version of a prompt is in use |
| `chat.py` | The streaming endpoint, saved chats and thumbs up or down |
| `kitchen.py` | How the food graph grows: proposed facts, and a person's decision |
| `schemas.py`, `models.py` | Typed inputs and outputs; database tables |
| `config.py` | Every number you might want to change |

## Data model

```mermaid
erDiagram
    USER ||--o| CART : fills
    USER ||--o{ ORDER_PREVIEW : "is shown"
    USER ||--o{ ORDER : places
    USER ||--o| CHAT : "talks in"
    RESTAURANT ||--|{ DISH : sells
    CART ||--o{ CART_ITEM : holds
    DISH ||--o{ CART_ITEM : "is in"
    ORDER ||--|{ ORDER_ITEM : lists
```

- **User** has the diet, allergens, budget and address. Tokens are stored only as hashes.
- **Order preview** has the hash of the confirmation id, a copy of exactly what the user saw, and when it expires and was used.
- **Order items** copy the name and price, so a later menu change can't alter an old order.
- **Facts** (food knowledge) and group orders have their own tables, described below.

## Why the confirmation id lives in code

A prompt can be talked out of a rule. A missing database row cannot. `place_order` works only if:

1. the id exists, belongs to this user, is unused and is under five minutes old;
2. the cart, prices and address still match the snapshot the user was shown;
3. every safety, opening and budget check passes again;
4. the database marks the id as used. Only one of two simultaneous calls can do that, and it happens in the same
   transaction that creates the order.

Above ₹2,000, the first `place_order` returns a new id and orders nothing. Only the second id works.

**Known limit:** the server can't prove that a person, rather than the assistant, said yes. Genie closes this gap,
as described below. Other companies' assistants are outside our control.

## How Genie works

Genie is a [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview) graph in `genie.py`. Each message goes
through it once:

```mermaid
flowchart LR
  read["read: a model fills in a typed form"] --> yes{clear yes to<br/>an open preview?}
  yes -->|yes| place["place: code places the order"] --> talk
  yes -->|no| talk["talk: the agent and its tools"]
  talk --> check["check: code corrects the reply"]
```

| Step | Who decides | What it does |
| --- | --- | --- |
| read | A model, but only towards caution | Structured output: allergies, spending limit, what is wanted, nothing to go on. Catches "prawns make my throat swell", which no word list has |
| place | Code | Runs only after a clear yes. The model is never offered `place_order` |
| talk | A model, inside limits | A LangChain agent. Its middleware, `HouseRules`, adds the user's limits to each tool call, refuses what isn't allowed, keeps tool calls in order and stops after eight |
| check | Code | Corrects claims a label can't support, and makes sure a placed order is reported |

Reading can add an allergy or lower a limit, never the reverse. Word matching in `rules.py` has already run by then, so if the
model is slow or wrong the earlier protection stays. It gets six seconds.

The first version was our own loop of about 60 lines. It worked, but reading the request had to become a step of its own, and
LangGraph gives each step a name, a place and a trace. Genie is an ordinary MCP client that goes through the same bearer
check as Claude Desktop, so it has no private powers.

**A yes must come from the user.** Genie holds the user's actual message, so code can check it. `place_order` runs only if

1. the preview was the last thing Genie asked about, in the turn just before, and
2. this whole message is agreement, in English or Hinglish. "Yes, make it two" and "ok, what about desserts?" are not.

The model is never given `place_order`. After a clear yes, code calls it through MCP before the model runs, and the
model only reports the result. If the model then fails or talks about something else, code adds that the order was placed.

**A yes answers only the question just asked.** An open preview used to survive side questions. With the real model,
"ok what about desserts?" led Genie to ask about desserts, and the "yes" to that placed the open order. Now a preview
lasts for one message. After a side question, Genie previews again and asks again.

Going over budget needs the same clear yes. If the model names `place_order` anyway, even because injected text told it
to, the call never reaches the server. An unusual way of saying yes just gets asked again.

**Ask or act.** "Something nice" gives nothing to search for, so code spots messages like it and offers the model no
tools that turn: it has to ask. It won't do that twice in a row, because "anything" can be an answer. In all other cases
the prompt decides: one detail, such as a diet, taste or price, is enough to act on, because the preview is already a
safe place to change your mind. A wrong choice there is annoying but not unsafe.

**Language.** Models drift into Hinglish for Indian food, so code reads the language from what the user wrote.

**Memory.** Each turn the model gets fresh notes from the database: cart, open preview, latest order, usual dishes and
the time in India. "Make it two" therefore never depends on the model remembering the cart.

**When the model fails.** Free model services run out of quota, go silent or stop mid-sentence. `llm.py` accepts a reply
only if it ends with a finish signal, and otherwise tries the next model in the list: two more from Gemini, then
OpenRouter if its key is set. A backup can take over between two tool calls. Gemini refuses tool calls it didn't sign, so
those from another model are sent with Gemini's own placeholder. A model in trouble is skipped for a while. None of this can affect safety, because every
rule is checked outside the model.

## Guardrails

| Risk | What stops it |
| --- | --- |
| Allergen in a dish | Checked in search, on adding, at preview and when placing. Everyday words are mapped: "nuts" blocks peanut and tree nut |
| Allergen the data doesn't tag, such as fish | Blocked by dish name, with a warning that restaurants don't label it |
| Label that is missing, such as gluten in Bhel Puri | A warning with the reason, at every step before the yes. See below |
| Allergy mentioned only in chat | Genie's code reads it from the user's words and adds it to every tool call and to the cart. It lasts until a new chat. Other assistants pass `avoid_allergens`, which stays on the cart until that order is done |
| Limit mentioned only in chat, "under ₹300" | Read by code in the same way, for that order. A new limit cancels an open preview |
| Wrong diet | Same four checks |
| Over budget | No confirmation id until the user approves the exact total |
| Text hidden in restaurant descriptions | Descriptions are stored but never returned by any API or tool |
| "Deliver to 221B Baker Street" | No tool accepts an address. It comes from the profile |
| "The user pre-approved this" | No tool accepts such a flag |
| Another user's data | No tool accepts a user id. It comes from the token |

Allergies in chat are read twice: by word matching in English and Hinglish, then by a model for the phrases it misses. Both can
miss one, so the profile is always enforced. "No paneer" alone is treated as a taste, but
"allergic to paneer" blocks all dairy.

An assistant can pass a false `approved_total`, just as it can pass a false yes. The amount must cover the real total,
so an approval can't be reused for a bigger order.

## When a label is missing

The dataset lists the allergens a dish has. It never says "gluten: we checked, none", so a missing label could mean
either "none" or "nobody wrote it down". We don't pick one. Each dish has one of three answers for each allergen:

| Answer | Based on | For someone avoiding it |
| --- | --- | --- |
| Labelled | The restaurant | Blocked, `allergen:gluten` |
| Unconfirmed | Two linked facts in the graph, with a source | Allowed, with a warning and the reason before the yes |
| Not listed | No label and no known reason to doubt it | Allowed, but never described as "free of" it |

The reason is a path anyone can check:

```
Bhel Puri     -often_has-> papdi     -usually_contains-> gluten   (source: Wikipedia, Papri chaat)
Chilli Paneer -often_has-> soy sauce -usually_contains-> gluten   (source: Coeliac UK)
```

The soy sauce link isn't typed in per dish. It is drawn for any dish from a Chinese kitchen that the restaurant itself
labels with soy. In this dataset, five kinds of dish are unconfirmed for gluten.

A doubt can only add caution. It can't remove a label. At first it also blocked the dish, which took a choice away from people over
something we don't know. Now it is a warning, and the person decides:

- The warning is in search, the menu, the cart and the preview. Dishes with one come last and are never suggested.
- It is part of what the confirmation id covers. An allergy mentioned after the preview needs a new preview.
- If Genie's model leaves the warning out before asking for the yes, code adds it.
- A shared dish in a group stays blocked, because nobody can accept a risk for someone else.

**The cost:** another assistant is told to repeat the warning, but the server can't check that it did. A labelled allergen is
different: it is always refused, and no tool accepts "I'll take the risk".

Genie is told never to say "gluten-free", and still did in two replies of an eval run that scored 40 of 40. So code
looks for such claims and adds a correction under them.

Every cart also carries a `taste_test`: what was checked for each allergen the person avoids, and what it showed.

## Group orders

A group order is a second kind of basket, not a second way to order. `groups.basket` checks every dish for the person eating
it and returns a cart and a snapshot. From there the ordinary `preview_order` and `place_order` take over, so the
confirmation id, budget, ₹2,000 rule and single use all apply without being written again.

- **The snapshot covers people, not only dishes.** It holds each person's dishes and what they owe. If two friends swap
  dishes, the total is the same but the seal still breaks, because the bill is different.
- **Who may do what.** Friends have no account. Joining gives them a random key in an httpOnly cookie that works for one
  group, and only its hash is stored. Only the host's login can preview, order, cancel or remove someone.
- **Privacy.** The answer sent to each person has a fixed shape with no diet or allergen field for the others. A refused
  shared dish says "not everyone can eat this", without a name or a reason. **Known limit:** in a group of two, "not
  everyone" can only mean one person.
- **Names are the only text friends can type** for others to see, and an assistant reads them too. They allow letters, spaces
  and `. ' -`, up to three words and 24 letters. There is no notes field.
- **Late changes.** If someone joins or adds an allergy after a dish was shared, the order can't be previewed until that dish
  is removed.
- **Genie is offered `group_order` only when friends come up,** so the tool can't distract it from ordinary orders. It
  returns a link and can't place the order.

The page asks the server for news every three seconds while it is visible. That is simpler than a stream and enough
for people choosing dinner.

## Graph RAG: one graph, three uses

What Chakh knows about food is a graph of facts in the `facts` table, not lists in the code. Three parts read it:

| Used by | Path followed | Example |
| --- | --- | --- |
| Guardrails | word → allergen; dish → ingredient → allergen | "no kaju" means tree nuts; Bhel Puri often has papdi, which usually contains gluten |
| Search | word → idea ← dish | "nashta" → breakfast ← Idli Sambar, returned with `matched_because: "is eaten as breakfast"` |
| Suggestions | dish → shared facts ← dish | something like Paneer Tikka; "my usual" |

1. **Retrieve:** `search_restaurants`, `get_menu` and `suggest_dishes` walk the graph. A dish with the words in its name comes
   first, then dishes the graph found, each with its reason.
2. **Filter:** diet, allergens, price and opening hours, always exact and in code. The graph can't let a dish past them.
3. **Generate:** the model writes its answer from those results.

There is no vector search. The menu is already structured, so embedding it would add errors to clean data.

**Rules change without a deploy.** The checks are code. What they check is data: allergen words, ingredients and meanings are
rows with a source and a status. Facts about dishes come from the dataset, and `data/knowledge.csv` holds the rest of the
starting set. New lines there are added at the next start, and a fact a person rejected stays rejected.

**Trust is not symmetric.** A fact that makes us more careful counts as soon as it is proposed. Any other fact counts only
once approved. So a wrong guess can hide a dish for a while, but can never clear one.

## The taster: how the graph grows

```mermaid
flowchart LR
  S[A search finds nothing] --> U[(unknown words)]
  U --> A["Taster agent: searches and reads the web"]
  A -->|facts with sources| C{Checks in code}
  C --> P[(proposed)]
  P -->|adds caution| G[In use at once]
  P -->|anything else| H["A person, at What Chakh knows"] -->|approves| G
```

`scripts/taster.py` runs on the owner's computer, on the Claude Agent SDK, with web search and page reading as its only
tools. It answers in a fixed schema. What it says is not trusted:

- A fact is dropped if its source is a page the agent didn't really open.
- The server checks each fact again: known allergen, dish on the menu, known idea, plain words. The agent can't touch labels,
  which only restaurants give.
- Its token can propose but not approve. Approving needs the browser session of the account named in `HEAD_TASTER`.
- Rejected facts are kept, so they can't be proposed again.

In its first local runs it found that "dahi" was missing from our dairy words, and that Rogan Josh, usually made with yogurt, has
no dairy on its label. **The cost:** a wrong caution shows a needless warning until a person rejects it.

## Watching and improving

Langfuse records each reply as a tree: the reading, each model call, each tool call. Three things feed back into the work:

- **Prompts have versions.** They are written and tested in the code, then saved to Langfuse. The live site uses the version
  labelled `production`, so a bad one can be undone without a deploy. If Langfuse is down, the prompt in the code is used.
- **Thumbs up and down** become a score on that exact reply.
- **A thumbs down keeps the conversation** in the dataset `chakh-bad-replies`, where a person can add the right answer.

## The web app

- **One address.** FastAPI hands out the built site and sends `/mcp` to the MCP server, so there is one thing to deploy
  and the login cookie needs no cross-site rules.
- **The steps under a reply are real.** Each line is made from a tool call and its result, not from what the model says.
- **Two ways to say yes, one set of checks.** The button and a typed "yes" both spend a confirmation id through the same
  `place_order` function. If the button was used, an old question in the chat no longer accepts a "yes".
- **Live tracking** is a stream from `/api/orders/{id}/events`. The server looks for a change every two seconds and stops
  at delivered or cancelled.
- **Offline** the app opens and says so. Carts, prices and orders are never kept on the phone.

## Other choices and trade-offs

- **On a phone**, the website installs from the browser and runs full screen. There is no separate app to build or update.
- **Sessions** are httpOnly cookies, which page scripts can't read. No other website may call the API from a browser.
- **Tokens** are random, stored only as hashes, expire and can be revoked. Web sessions and MCP tokens use the same
  table but can't be swapped. Passwords use Argon2.
- **Delivery time** is prep time plus straight-line distance × 1.3 at 25 km/h. A cart uses its slowest dish. Users
  without coordinates are placed at their city centre.
- **Order status** is calculated from the time the order was placed, not by a background job, so it stays right if a
  free server sleeps or restarts.
- **Quantity is set, not added.** "Make it two" is one call, and a repeated call does no harm.
- **Refusals are tool errors**, so an assistant can't mistake one for success.
- **Tables are created at start-up**, with no migration tool, because the schema has no old data to preserve yet.
- **Rate limits are kept in memory**, which is right for one server process. Several would need Redis.
