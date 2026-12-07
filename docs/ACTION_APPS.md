# Apps that act for people

Most apps answer a question: the inputs go in, facts come out, and Pippa
writes the reply. An **app that acts for people** (an "action app") goes one
step further: it **does something** for the person who asked, such as booking
a table or an appointment, using some of their details (their name, their
phone number), **only the ones they allowed**, sent **only to the services the
app declared**, and **only after they press Confirm** on Pippa's card.
**Your app never sees a person's details: Pippa fills the references.** The app holds placeholders, `{"$pippa": "phone"}`, and
Pippa puts the real values in on the way out.

This page is everything you need to build one: when to make one, the four
manifest blocks, what the person sees, what Pippa enforces, how to test it
without a network, how to try it against Pippa's booking sandbox, and what a
reviewer checks. `examples/table_booker/` is a whole working example, with
its tests: copy from it.

It needs Pippa's SDK 0.3.0 or later. The SDK is not in this repository: the
build installs the version Pippa's apps run on, the one Pippa names for every
build, and your app runs with the same one.

---

## What an action app is, and when to make one

Make one when the job ends in **a change somewhere else** that the person
would otherwise make themselves: a booking, a cancellation, an appointment.
The app looks things up first (free tables, free slots), then prepares the
change, and Pippa asks the person to confirm it.

| Good fit | Not an action app |
|---|---|
| book a table, a haircut, a physio appointment | answering a question about a booking (an ordinary app does that) |
| cancel or move a booking it made | anything that takes a payment: not possible in this version |
| put the person on a waiting list | sending messages or emails on their behalf |
| | anything that needs the person's password or account (`connectors:`, `secrets:` stay refused) |

An action app is an ordinary app with four more blocks in its manifest. It can
also use Pippa's AI models (`docs/AI_APPS.md`); its model can then only
*propose*, like the rest of the app.

**Pippa's booking sandbox** (`https://sandbox.getpippa.ai`) is a pretend
booking service that Pippa runs for exactly this: made-up restaurants and
appointment providers, real availability, real bookings that nobody turns up
to, and failures on demand. Build against it first: "Pippa's booking
sandbox", below, has its routes, its special restaurants and its faults.

---

## How it works for the person

```mermaid
sequenceDiagram
    participant P as The person (Pippa chat)
    participant Pi as Pippa
    participant A as Your app
    participant S as The service (sandbox)
    P->>Pi: "Book a table for 2 at Luigi's on Saturday at 7"
    Pi->>A: run the outcome (inputs)
    A->>Pi: look up free tables (call.http.get)
    Pi->>S: GET, checked by Pippa
    A->>Pi: call.data.require("name", "phone")
    Pi-->>P: first time: consent card (what, why, where)
    P->>Pi: Always allow / Just this time
    Pi->>A: the same question again
    A->>Pi: call.actions.propose("book_table", ...)
    Pi-->>P: your answer + confirmation card (the exact request)
    P->>Pi: Confirm
    Pi->>S: the stored request, once, with an Idempotency-Key
    Pi-->>P: "Done: Book a table - LUI-8F3K2 (Luigi's, 2026-12-12, 19:00)"
```

Step by step:

1. **The person asks.** Pippa picks your app (or they pick it with `@`) and
   runs the outcome with the inputs it pulled out of the message, as for any
   app. An action app runs only on its owner's own messages in their own
   Pippa chat: never on a message somebody else sent them.
2. **The app looks things up** with `call.http.get`: free tables, free slots.
   Pippa sends each lookup on to the service and passes the answer back. A
   lookup carries none of the person's details.
3. **The app asks for the details it needs** with `call.data.require(...)`.
4. **The first time, Pippa shows a consent card** and the run stops there. The
   card is Pippa's, built from your manifest, never from your app's words:
   *"Table Booker would like to use your details"*, one row per detail with
   its label, your `why` (as *"Table Booker says: ..."*) and the value that
   would be shared (or a box to type it in when Pippa has none), *"Sends to:"*
   your hosts, and your privacy note under *"Why and where"*. Three buttons:
   - **Always allow for Table Booker**: remembered. Next time there is no
     consent card, only the confirmation card.
   - **Just this time**: for this request only. The confirmation card that
     comes right after it (the same question, run again) lists those details
     under *"Shared just this time"*. Next time Pippa asks again: in *Ask every
     time* mode the next question goes straight to its confirmation card,
     which lists them under *"Shared just this time"* too, and Confirm is
     then the person's OK for them.
   - **Don't allow**: nothing is shared, and Pippa says *"OK — I didn't share
     anything with Table Booker."*
   A consent card expires after **15 minutes** (*"This request expired.
   Nothing was shared."*).
5. **After a yes, the same question runs again**, from the start, and this time
   the details are there. Write the app so that running it twice is harmless:
   it only looks things up before it proposes.
6. **The app proposes** the change with `call.actions.propose(...)` and
   answers with a short narrative ("A table at 19:00 is free. Press Confirm on
   the card below.").
7. **Pippa shows the confirmation card**, under your answer: *"Confirm: Book a
   table"*, your app and author name, *"What happens:"* your action's
   description, *"Sends to:"* the host, a table of **every field that will be
   sent** (the person's own details marked as such, shown from what they
   saved: Pippa stored references, not values), *"Can't be undone"* for an
   irreversible action, and *"Show the exact request"* with the method, URL,
   headers (your key as *"Bearer (app key)"*) and body, never cut. **Confirm** and **Cancel**, and a countdown: a card expires after
   **five minutes** (*"This request expired. Nothing was sent."*). **Every
   action has this card, every time**: nothing is ever sent without the
   person's Confirm, and a typed "yes" never confirms (*"Use the Confirm button
   on the card above — I never confirm from a typed message."*).
8. **On Confirm, Pippa fills the person's details into the request it
   stored, sends it**, once, forgets the values, and posts
   the result itself: *"Done: Book a table - LUI-8F3K2 (Luigi's, 2026-12-12,
   19:00)"* from your result pointers (below), or one of its own sentences when
   the service said no or did not answer. **Your app is not run again.**

The person can change their mind at any time on the **Connected apps & data
sharing** page (Profile): switch an app between *Always allow* and *Ask every
time*, stop sharing a detail or everything (which also cancels a card that is
still open), and read the history of what was shared with whom. Details
already sent are held by that service under its own policy.

---

## The four blocks, field by field

An action app declares **all four** of `data_scopes`, `destinations`,
`actions` and `privacy_note`, or **none**. A manifest that names one of them
is an action app's: Pippa says what is missing rather than ignore it. Inside
the blocks, a field Pippa does not know is refused. `scripts/check.py` runs
the SDK's own validator, so a mistake shows there, with the field named,
before you push.

```yaml
agent_types: [personal]           # exactly this, for an action app

data_scopes:                      # 0 to 12; ids from the list below
  - id: name
    why: "The restaurant needs a name for the booking."
  - id: phone
    why: "The restaurant calls this number if your booking changes."
  - id: party_size                # an input: listed so people and review see it
    why: "To book a table of the right size."

destinations:                     # 1 to 5
  - host: sandbox.getpippa.ai
    purpose: "Pippa's booking sandbox: pretend restaurants for testing."

actions:                          # 1 to 10
  - id: book_table
    title: "Book a table"
    description: "Books a table at the restaurant you chose, for the day, time and number of people on this card."
    irreversible: true
    destination: sandbox.getpippa.ai
    method: POST
    path: /v1/restaurants/{restaurant_id}/bookings
    sends: [name, phone, party_size]
    idempotency: honoured         # optional, reviewed
    result:                       # optional, recommended
      reference: /booking/reference
      details: [/booking/restaurant_name, /booking/date, /booking/time]

privacy_note: >-
  Table Booker sends your name and phone number to the restaurant's booking
  system, only when you confirm a booking. It never sees them itself and keeps
  nothing: Pippa holds your details and shares them only with your OK.
```

### `data_scopes`: the details it may ask for

| Field | Rule |
|---|---|
| `id` | One of the details on Pippa's list (next section), each at most once. Anything else is refused: *"'x' is not a detail Pippa can share. Use one of: ..."*. |
| `why` | 8 to 200 characters, no hidden characters. **The person reads it on the consent card** before saying yes: say who gets the detail and what for. |

There is no `app_reads`. An app never reads a person's value, so a scope
marked `app_reads: true` is refused: *"app_reads is not supported: Pippa
fills your app's references; your app never sees the value"*. Use the detail
as a reference where it is sent instead: `call.data.ref("phone")` in a
proposal's `json`, which Pippa fills in when the person confirms.

At most 12. An app that needs none of the person's details (it only sends
what they say in the message) declares `data_scopes: []`.

### `destinations`: where it may send anything

| Field | Rule |
|---|---|
| `host` | An exact host name, written in lower case: `sandbox.getpippa.ai`, `api.tables.example.com`. At least two labels; no `https://`, no port, no path, no `*`, not an IP address. Not `localhost`, nor anything ending `.local`, `.internal`, `.amazonaws.com` or `.getpippa.ai` except the sandbox. Not a payment service. Each at most once. |
| `purpose` | 8 to 200 characters: what the service is. The person reads it on both cards. |

1 to 5 destinations. Every request the app makes goes to one of them, over
https on port 443, and nowhere else.

### `actions`: what it can do

| Field | Rule |
|---|---|
| `id` | 2 to 40 of `a-z`, `0-9` and `_`, starting with a letter; unique. |
| `title` | 3 to 60 characters. The card says *"Confirm: <title>"*, so a verb: "Book a table". |
| `description` | 20 to 300 characters: what happens when the person confirms. The card says *"What happens: <description>"*. |
| `irreversible` | Required, `true` or `false`. `true` puts *"Can't be undone"* on the card; `false`, *"You can undo this with <App>"*. Every action is confirmed either way; a reviewer checks the answer is honest. |
| `destination` | One of the hosts under `destinations`. |
| `method` | `POST`, `PUT`, `PATCH` or `DELETE`. Never `GET`: *"GET is a lookup, not an action"*; look things up with `call.http.get`. |
| `path` | Starts with `/`, at most 200 characters of `A-Z a-z 0-9 / _ . ~ { } -`, no `.` or `..` segment. A `{param}` (lower case, `_`) is a whole segment, filled from `path_params` when the app proposes. |
| `sends` | The scopes this action may carry, each one declared under `data_scopes` (`[]` for none). A reference to any other is refused. |
| `idempotency` | Optional, only `honoured`: the service honours an `Idempotency-Key` (below). Reviewed. |
| `result` | Optional: JSON pointers into the service's answer, for the line Pippa posts afterwards (below). |
| `takes_payment` | Only `false`, or left out. `true` is refused: no payments. |

1 to 10 actions.

### `privacy_note`

40 to 1000 characters, shown on the store page and on the consent card. More
in "The privacy note", below.

### The rest of the manifest

- **`agent_types` is exactly `[personal]`.** An action app acts for one
  person, in their own Pippa.
- **No input asks for the person's details.** An outcome input whose name or
  description asks for a name, an email address, a phone number, an address
  or location, or a birthday (`contact_phone`, `guest_name`, "the person's
  email") is refused: *"inputs: ask for phone with data_scopes, not as an
  input"*. Details go through `data_scopes`, where the person sees and
  decides; never through an input Pippa's model fills in from the chat. An
  input for something that is not theirs, such as `restaurant`, is fine.
- **A version that adds a detail, a destination or an action asks people
  again.** People who installed an older version see the new permissions
  before they get it, as with any new capability. Their *Always allow* carries
  over only while the new version sends no more, and to no new place, than
  the version they allowed.

---

## The details Pippa can share

The list is Pippa's, and the same in every app (`pippa_agentapp_sdk.SCOPES`):

| id | kind | What the person sees on a card | The app gets |
|---|---|---|---|
| `name` | profile | Your name | a reference |
| `email` | profile | Your email address | a reference |
| `phone` | profile | Your phone number | a reference |
| `location` | profile | Your town or area | a reference |
| `calendar_availability` | profile | When you're busy (next 14 days, times only) | a reference |
| `party_size` | request | Number of people | read it from `call.inputs` |
| `date_time` | request | Date and time | read it from `call.inputs` |
| `notes` | request | Notes | read it from `call.inputs` |

- **Profile** details come from the person's sharing profile, which Pippa
  keeps. They need the person's OK (the consent card). Your app never sees a person's details: Pippa fills the references. The app
  gets a **reference**, `{"$pippa": "phone"}`, which Pippa replaces with the
  value when the person presses Confirm on the card. Pippa holds the details;
  the app holds a placeholder. That goes for `location` and
  `calendar_availability` too: they can only be *sent*, in a confirmed
  request.
- **A lookup carries no personal details.** Your app never sees a person's details, and they only ever leave Pippa inside a request the person confirmed on Pippa's card. A `$pippa` reference is allowed only in
  a proposal; a lookup that holds one is refused before anything is sent
  (`RequestNotAllowed`, detail `reference_in_lookup`), whatever the person
  allowed. To search near someone, ask them where (an input), or let them type it. The example's "restaurants near me" has a `city` input, and asks
  "Which town or area?" when the message names none:
  `call.http.get(".../v1/restaurants", params={"city": call.inputs["city"]})`.
- **Request** details (`party_size`, `date_time`, `notes`) are what the person
  says in the message: they are inputs, extracted like any other. They need no
  OK and can never be a reference. They are listed under `data_scopes` only so
  that the store page and the reviewer can see what the app sends. Asking for
  one with `call.data.require` raises `ScopeIsAnInput`.

### Keep the list short

Ask for the fewest details the job needs, and give each a specific `why`.
Every one is a row on the consent card, a reason for the person to say no,
and a question in review. A detail that no action sends should not be
there. `scripts/check.py` warns about a `why` that would fit any
app ("Needed for the app to work.") and about more than three of the person's
details.

---

## Writing the code

Three capabilities on the `Call`, only for an app that declares the four
blocks:

```python
details = call.data.require("name", "phone")       # one round trip, every one checked
# {"name": {"$pippa": "name"}, "phone": {"$pippa": "phone"}}: references, never values
ref = call.data.ref("phone")                       # {"$pippa": "phone"}, no round trip

near = call.http.get("https://sandbox.getpippa.ai/v1/restaurants",
                     params={"city": call.inputs["city"]})   # the town the person typed: never a reference

answer = call.http.get("https://sandbox.getpippa.ai/v1/restaurants/luigis-soho/availability",
                       params={"date": "2026-12-12", "party_size": 2})
if answer.ok:
    free = answer.json()["slots"]

proposal = call.actions.propose(
    "book_table",
    path_params={"restaurant_id": "luigis-soho"},
    json={"name": details["name"], "phone": details["phone"], "party_size": 2,
          "date": "2026-12-12", "time": "19:00"},
)
return Result(data={"status": "waiting_for_confirm"},
              narrative="A table at 19:00 is free. Press Confirm on the card below to book it.")
```

**`call.data.require(*scopes)`** asks Pippa whether this run may use each
detail and returns a dictionary of references, one per detail, never a value.
If the person has never decided about the app it raises **`ConsentNeeded`.
Never catch it.** It is deliberately not an `ActionError` (nor an
`AgentAppError`), so `except ActionError:` around a lookup lets it through on
its own; only a bare `except:` or `except Exception:` would catch it, so never
write one around `call.data`, `call.http` or `call.actions`. Pippa has already
marked the run: it ends as "needs consent" whatever the app returns, Pippa
shows the consent card, and if the person says yes the same question runs
again. An app that catches it and answers anyway is ignored. `ScopeNotDeclared` means the manifest does not
declare it; `ScopeIsAnInput` that it is `party_size`, `date_time` or `notes`.
**`call.data.ref(scope)`** is the reference without a round trip: whether the
person allowed it is checked when a request carries it.

**`call.http.get(url, params=None, headers=None)`** is a **lookup**: GET only,
no body, at a declared host written exactly as declared, `https`, port 443,
no user name, no fragment, and no unencoded space, backslash, backtick or
`| { } [ ] ^ " < >` in the URL (pass values as `params`: they are encoded for
you). `params` values are text or numbers. **A lookup carries no personal
details**: a `$pippa` reference anywhere in it (`call.data.ref(...)`, or what
`call.data.require` answered) is refused before anything is sent
(`RequestNotAllowed`, detail `reference_in_lookup`). The answer comes back
exactly as the service gave it. Headers may be `accept`,
`content-type`, `authorization` or `x-api-key` holding exactly the app's own
key (`app_secrets`, `docs/API_APPS.md`), or `Bearer ` or `Token ` and it,
nothing more, and `x-sandbox-fault` to the sandbox; nothing else. The answer is an
`HttpResponse`: `status`, `headers` (only `content-type`, `location` and
`retry-after`), `text`, `json()` and `ok`. A service's own error, a 404 say,
is an answer, not an exception. A redirect is never followed: a 3xx comes back
with its `location`.

**`call.actions.propose(action_id, path_params=None, query=None, json=None,
headers=None)`** asks the person to confirm one declared action. Pippa checks
it against the declaration (method, host and path come from the manifest,
never from the app), stores the exact request **with its references** and
shows the card; it fills the person's details in only when they press
Confirm. It returns a `Proposal` (`id`, `expires_at`, `action`).
`path_params` fill the `{param}`s (text or whole numbers, one segment of
`A-Z a-z 0-9 . _ ~ -` each); `query` values are text of at most 200
characters, numbers or references; `json` is the body, at most 16 KB, in which
a reference stands for one of the person's details: only scopes in the
action's `sends`. **One proposal per run**, and a refused one counts: after
any refusal the run's next proposal is `OneProposalPerRun`, so fix the
request rather than retry it. A newer proposal from the same app replaces the
person's older open card (*"Replaced by a newer request."*).

Tell the person what you prepared in the `narrative`, in a sentence or two,
and that it waits for their Confirm. Do not repeat the card: Pippa draws it.

### An app that uses Pippa's AI models

A model can only **propose**, like the rest of the app. Give it a tool that
proposes; the person confirms on Pippa's card:

```python
@tool
def propose_booking(restaurant_id: str, date: str, time: str, party_size: int) -> dict:
    """Prepare a booking for the person to confirm on Pippa's card. Nothing is booked until they confirm."""
    details = call.data.require("name", "phone")
    proposal = call.actions.propose("book_table", path_params={"restaurant_id": restaurant_id},
                                    json={"name": details["name"], "phone": details["phone"],
                                          "party_size": party_size, "date": date, "time": time})
    return {"proposal": proposal.id, "status": "waiting for the person to confirm on Pippa's card"}
```

The model only ever sees references, never the person's values. A second
proposal in the same run comes back to it as an error it can read. Inside a
tool, `ConsentNeeded` is not turned into a tool result: it ends the loop, and
Pippa asks the person.

---

## What Pippa enforces

These are not rules you are asked to follow: Pippa makes them true, whatever
the code does.

- **Only the details the person allowed.** A detail the person has not said
  yes to stops the run with a consent card. A detail the manifest does not
  declare is refused (`ScopeNotDeclared`) and recorded.
- **References are filled by Pippa.** The app gets `{"$pippa": "phone"}`, not
  the number, for every detail. Pippa puts the value in when a request leaves,
  only in an action that `sends` it, and only when the person presses
  Confirm. A lookup never carries one (`reference_in_lookup`). A reference
  outside `sends` is refused (`UndeclaredData`). Pippa never compares what
  your app wrote with the person's details, and never rewrites an answer:
  text is just text.
- **The card shows everything that is sent.** Any text with a character a
  person cannot see (a control character other than a line break or a tab, a
  zero-width, bidi or tag character, any other Unicode "default ignorable"
  character such as a variation selector, so an emoji's `U+FE0F` too, a
  Hangul filler, the Braille blank `U+2800`, a line or paragraph separator) is
  refused (`RequestNotAllowed`, detail `invisible_characters`), and so is an
  `authorization` or `x-api-key` header that is anything more than your key
  (detail `bad_header`): the card shows it as *"Bearer (app key)"*, so it may
  hold nothing else.
- **Lookups are GET only, to declared hosts.** Exactly the host as declared,
  https on 443, no redirects followed, no undeclared header. Anything else is
  refused (`DestinationNotDeclared`, `RequestNotAllowed`) and recorded, and
  Pippa's team is alerted.
- **An isolated network.** An action app runs where it has **no internet at
  all**: `urllib`, a socket, a DNS lookup, all fail. The only way out is
  through Pippa (`call.http.get` and `call.actions.propose`).
- **Every action is confirmed.** There is no way to perform an action
  without the person's Confirm on Pippa's card, with or without a model. The
  card is built from the stored request, never from the app's words, and a
  typed "yes" never confirms.
- **No payments.** A payment detail (`card_number`, `iban`, ...),
  `takes_payment: true`, a payment service's host (Stripe, PayPal, Adyen,
  Braintree, Square, Checkout.com, Worldpay, Klarna) and anything that looks
  like a card number in any request (written with spaces, dashes, dots,
  slashes or any digits at all) are refused: *"Payments aren't supported
  yet: an app can't take payments or ask for payment details. Remove 'x'."*
  Pippa reads every stretch of 13 to 19 digits in a run of digits (where a
  space, `-`, `.`, `/` or `_` may stand between two of them), so a number
  beside the card ("party of 2: 4111 ...") does not hide it, and a long
  number of your own (an order id of 16 digits) may be refused too: send it
  with letters in it, or split by a comma.
- **Apps with models only propose.** The same rule, for the same reason: a
  model can never make anything happen by itself.
- **Limits of one run.** 30 requests through Pippa (details, lookups and the
  proposal together), one proposal, a lookup's answer at most 1 MB, 15
  seconds per try at a service, and **30 seconds** for the whole run of an
  action app without models (an app with models has its `max_seconds`, 60
  unless it says otherwise). The fakes keep the same 30 seconds.
- **The version a run started with.** If you push a new build of the same
  version while a question is running, Pippa stops that run (*"This app
  changed while it was working, so it stopped. Try again."*).
- **Links.** In your narrative, a link to any host you did not declare
  becomes *"(link removed)"*. Text on Pippa's cards is plain: no links, no
  hidden characters.
- **Until a version is approved**, only you can use it to act, at most 100
  requests to services a day (`egress_quota`), and its cards say *"Not
  reviewed by Pippa yet."* Your testers can use it too only while every host
  it declares is Pippa's sandbox.
- **What is kept.** Pippa records which details went to which host, when, for
  which action and how it ended: never the values. Your app keeps nothing, as
  every app.

---

## Result pointers

After a confirmed action succeeds, Pippa posts the result itself, from the
service's answer. Tell it where to look with `result`: [JSON
pointers](https://datatracker.ietf.org/doc/html/rfc6901) into the answer.

```yaml
result:
  reference: /booking/reference                       # required in a result
  details: [/booking/restaurant_name, /booking/date, /booking/time]   # at most 3
```

With the sandbox's answer `{"booking": {"reference": "LUI-8F3K2",
"restaurant_name": "Luigi's", "date": "2026-12-12", "time": "19:00", ...}}`
the person reads:

> Done: Book a table - LUI-8F3K2 (Luigi's, 2026-12-12, 19:00)

Each value is plain text (a number is fine), cleaned and cut to 60
characters; a link in it to another host is removed. Without `result`, or
when the reference is not in the answer, Pippa says *"Done: Table Booker
completed "Book a table"."*. Pippa's other sentences:

| What happened | The person reads |
|---|---|
| the service answered 2xx | *"Done: Book a table - LUI-8F3K2 (...)"* |
| the service said no (4xx) | *"Table Booker couldn't complete "Book a table": the service said no (409). Nothing else was done."* |
| no answer Pippa can read as a yes or a no (a 5xx, a 3xx, a timeout) | *"I couldn't confirm whether "Book a table" went through. Check with the service before trying again."* |
| the person pressed Cancel | *"Cancelled. Nothing was sent."* |
| the card expired | *"This request expired. Nothing was sent."* |
| a newer proposal replaced it | *"Replaced by a newer request."* |

Point only at what helps the person find their booking again: a reference, a
place, a time. Never at one of their details (the sandbox masks the phone in
its answer anyway).

---

## Idempotency-Key and `idempotency: honoured`

Pippa sends every confirmed request with the header **`Idempotency-Key:
pippa-<proposal id>`**: one key per proposal, the same on every try. A service
that honours it (as the sandbox does) treats a second request with the same
key as the first one again, so a retry can never book twice.

Pippa tries a confirmed request again, with the same key, at most 3 times
within 45 seconds:

- always, when it **never left** (the service could not be reached: DNS,
  connection, TLS). Nothing was sent, so trying again is safe for any service;
- and, **only for an action that says `idempotency: honoured`**, also on a
  timeout, a `429` or a `503`, where the service may already have done it.

Say `idempotency: honoured` only when the service's documentation says it
honours `Idempotency-Key`; a reviewer checks. Without it, a timeout ends as
*"I couldn't confirm whether..."* rather than risk a second booking. The
sandbox honours it (its `flaky` fault proves it: the first try with a key fails
`503`, the retry succeeds, booked once).

A card for exactly the same request the person confirmed in the last 24 hours
says *"You confirmed the same request at <time>."*, so a booking is not made
twice by accident in two conversations.

---

## When Pippa says no: the errors

All but `ConsentNeeded` are `ActionError`s (an `AgentAppError`) with a `code`
and a `user_message` written for a person, and none holds the person's
details. `ConsentNeeded` is an `ActionSignal`: not an `ActionError`, so
`except ActionError:` never swallows it. **Let them reach
Pippa**, except where the table says to answer yourself: the sentence is
already fit to show.

| Error | When | What the person reads |
|---|---|---|
| `ConsentNeeded(scopes)` | they have not allowed these details yet. **Never catch it** (it is not an `ActionError`, so `except ActionError` is safe): Pippa shows its consent card. | the consent card |
| `ScopeNotDeclared` | a detail the manifest does not declare | "This app asked for a detail it didn't declare, so Pippa refused." |
| `ScopeIsAnInput` | `party_size`, `date_time` or `notes`: read it from `call.inputs` | "This app asked for one of your details in a way Pippa doesn't allow." |
| `DestinationNotDeclared(host)` | a host the manifest does not declare, or not written as declared | "This app tried to contact a service it didn't declare, so Pippa blocked it." |
| `ActionNotDeclared` | an action id the manifest does not declare | "This app tried to do something it didn't declare, so Pippa refused." |
| `UndeclaredData` | a reference to a detail outside the action's `sends` | "This app tried to send one of your details where it didn't say it would, so Pippa blocked it." |
| `OneProposalPerRun` | the run has proposed already | "This app can ask you to confirm only one thing at a time." |
| `PaymentDataRefused` | something that looks like a card number in a request | "This app tried to send payment details, which Pippa doesn't allow." |
| `RequestNotAllowed` (`detail`) | a URL, header, path, query or body rule (`not_https`, `port`, `url_characters`, `header`, `bad_header`, `invisible_characters`, `path_params`, `reference`, `reference_to_input`, `body_too_large`, ...) | "This app tried to send a request Pippa doesn't allow." |
| `DestinationTimeout` (retryable) | the service did not answer in 15 seconds. Catch it and answer yourself if you have something useful to say. | "The service this app uses took too long to answer. Try again in a moment." |
| `DestinationUnreachable` (retryable) | the service could not be reached | "This app couldn't reach the service it uses just now. Try again in a moment." |
| `ActionsUnavailable` (`code`) | Pippa cannot act for anybody right now: switched off, paused, the run is over or out of time (`run_closed`; detail `version_changed` when a new build of the version was pushed mid-run), too many requests | "This app can't act for you right now. Try again later." (one sentence per `code`: `actions_paused` "This app's actions are paused right now.", `limit_reached` "This app stopped before finishing: it made too many requests for one question.", `egress_quota` "This app has made too many requests today. Try again tomorrow.") |

The service's own refusals are not errors: a lookup that gets `409` or `422`
comes back as an `HttpResponse`. Read the service's error code (the sandbox's
is in `{"error": {"code": ...}}`) and raise an `AgentAppError` of your own
whose `user_message` says what to change: *"That restaurant can't seat that
many people at one table."*

Pippa's own sentences around the cards, for when the person asks you what
they saw:

| Sentence | When |
|---|---|
| "OK — I didn't share anything with Table Booker." | they pressed Don't allow |
| "This request expired. Nothing was shared." | a consent card waited more than 15 minutes |
| "Table Booker keeps asking for more details, so I stopped. Nothing was shared." | the app asked for more details after two consent cards in one turn |
| "Table Booker can't act for you right now. Try again later." | Pippa's actions are switched off |
| "Table Booker's actions are paused right now." | Pippa paused this app's actions |
| "Table Booker can't act for you yet: it isn't set up safely. Its builder has been told." | the version is not in Pippa's isolated network: push again |
| "Use the Confirm button on the card above — I never confirm from a typed message." | they typed "yes" with a card open |

---

## The privacy note

Plain words, for the person deciding whether to say yes. Say, in this order:

1. **which details** the app sends (name every one an action `sends`);
2. **to whom** (the service, by what it is);
3. **when** (only when they confirm);
4. **what is kept**: the app keeps nothing; Pippa holds their details.

> Table Booker sends your name and phone number to the restaurant's booking
> system, only when you confirm a booking. It never sees them itself and keeps
> nothing: Pippa holds your details and shares them only with your OK.

No legal language, no "we may", no promises the app cannot keep.
`scripts/check.py` warns when the note does not name a detail an action
sends.

---

## Pippa's booking sandbox

`https://sandbox.getpippa.ai`: pretend restaurants and appointment providers.
JSON in and out; dates `YYYY-MM-DD` and times `HH:MM` (on the hour or half
hour), London time, from today up to 60 days ahead. Errors are
`{"error": {"code": "slot_unavailable", "message": "..."}}` with the right
status: program against `code`. Every POST takes an `Idempotency-Key`. It
keeps bookings 48 hours, logs nothing personal, keeps phone numbers and
emails only as a keyed hash, and never echoes one in full (a phone comes back
as `•••• ••• •23`, its last two digits). Use made-up details when you try it.

| Route | What it does |
|---|---|
| `GET /v1/restaurants?city=&area=&cuisine=&q=` | `{"restaurants": [...]}`: `id`, `name`, `cuisine`, `area`, `city`, `price_level`, `opens`, `closes`, `max_party`, `description`. `city` and `area` match the whole value or the place's name as whole words in it ("Soho, London" finds London; "Londonderry" does not). `q` finds the text exactly as written in the name, cuisine, area, city or description: "Luigis" does not find "Luigi's", so to match a name the person typed, list the restaurants and compare in your code, as the example does |
| `GET /v1/restaurants/{id}` | `{"restaurant": {...}}`, or 404 `not_found` |
| `GET /v1/restaurants/{id}/availability?date=&party_size=` | `{"date", "party_size", "slots": ["18:00", ...]}`: about a third of the times are taken, always the same ones |
| `POST /v1/restaurants/{id}/bookings` `{name, phone, party_size, date, time, email?, notes?}` | 201 `{"booking": {"reference": "LUI-8F3K2", "restaurant_name", "date", "time", "party_size", "status": "confirmed", ...}}`; 409 `slot_unavailable`; 422 `missing_field`, `bad_phone`, `bad_date`, `bad_time`, `party_too_large`, `notes_too_long` |
| `GET /v1/bookings/{reference}?phone=` | the booking, only with the phone it was made with (404 otherwise) |
| `POST /v1/bookings/{reference}/cancel` `{phone}` | `{"booking": {..., "status": "cancelled"}}` |
| `GET /v1/providers?kind=&city=&service=&q=`, `GET /v1/providers/{id}` | appointment providers: `cut-above` (hairdresser), `bend-physio`, `smile-dental`, `paws-vets`, each with `services` |
| `GET /v1/providers/{id}/slots?date=&service=` | `{"date", "service", "slots": [...]}` |
| `POST /v1/providers/{id}/appointments` `{name, email, service, date, time, phone?, notes?}` | 201 `{"appointment": {"reference": "CUT-7QX2M", ...}}` |
| `GET /v1/appointments/{reference}?email=`, `POST /v1/appointments/{reference}/cancel` `{email}` | look up and cancel, with the email it was made with |

The ordinary restaurants are `luigis-soho`, `dishoom-ish`, `the-green-room`,
`harbour-fish`, `north-star-ramen`, `bistro-du-coin`, `copper-kettle` and
`pho-street`. These misbehave on purpose:

| Id | What it does |
|---|---|
| `the-full-house` | always fully booked: no slots, and booking answers 409 `slot_unavailable` |
| `slow-burn` | every answer takes 12 seconds |
| `glitch-kitchen` | reading works; booking answers 503 `temporarily_unavailable` |
| `tiny-table` | parties of at most 2 (422 `party_too_large`) |
| `always-busy` | a provider with no free slots |
| `flaky-clinic` | a provider whose booking answers 500 |
| `sleepy-surgery` | a provider whose every answer takes 12 seconds |

The header `X-Sandbox-Fault` makes any request fail the way you choose:
`timeout` (25 seconds, then 504: longer than Pippa waits), `slow` (8 seconds),
`error` (500), `unavailable` (503), `no_availability` (no slots; bookings 409),
`flaky` (503 the first time an `Idempotency-Key` is seen, then a normal answer).
An app may send it to the sandbox only, in a lookup or a proposal.

---

## Testing without a network

Tests never open a socket (`conftest.py` closes them), and an action app
never could anyway. Two fixtures stand in for Pippa and for its sandbox, in
the test's own process, built on the SDK's `FakeActionPlatform` and
`FakeBookingSandbox`, which follow the same rules in the same order as Pippa:

```python
from datetime import datetime, timezone

from app import App

NOW = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
BOOK = {"restaurant": "Luigi's", "date": "2026-12-05", "time": "12:00", "party_size": 2}


def test_it_proposes_and_books_only_on_confirm(fake_actions, fake_sandbox):
    run = fake_actions.run(App(), "tables.book", BOOK, now=NOW)
    assert run.status == "completed" and run.proposal is not None
    assert fake_sandbox.bookings() == []              # the card is up; nothing sent
    done = fake_actions.confirm()                     # the person presses Confirm
    assert done.state == "succeeded"
    assert done.result_text.startswith("Done: Book a table - LUI-")
```

- **`fake_actions.run(App(), outcome_id, inputs, now=NOW)`** runs one outcome
  as Pippa does and returns how the run ended: `status` is `completed`,
  `needs_consent` or `failed`; `proposal` is the one Pippa holds (from the
  platform, never from what the app returned); `consent` the consent card's
  request; `result` the app's `Result`. The platform's clock starts at `now`.
- **The person.** Before the first run, set `fake_actions.profile` (made-up
  details by scope id; the default is a made-up Ada Example) and
  `fake_actions.mode`: `remember` (the default: as if they had pressed
  *Always allow*), `none` (never asked: the first use ends `needs_consent`),
  or `ask`. Then play them: `decide("always" | "once" | "deny",
  values={...})` on a consent card, `confirm()`, `cancel()`, `card()` (the
  card's data: `fields`, `request`, `state`), `advance(seconds)` (a card
  expires after 300). Once the first run has made the platform, `profile`,
  `mode` and `granted` are **live**: after `decide("always")`, `mode` reads
  `remember` and `granted` the remembered details, and setting one changes
  the platform's, as the person's data-sharing page would.
- **Pippa fills in at Confirm.** `run.proposal.body` holds the references
  (`{"$pippa": "phone"}`); `card()` shows the person's details from
  `profile`; `confirm()` fills them in from `profile` as it is then. A detail
  with no saved value then is `confirm().refused == "values_missing"`, and
  nothing is sent.
- **What happened.** `history` (which details went where: never a value),
  `lookups`, `blocked` (what Pippa refused to send), `audit`, `ops` (every
  request the app made, with references, not values).
- **`fake_sandbox`** is the sandbox in your process: the same restaurants and
  providers, availability, validation, `Idempotency-Key` replays and
  `X-Sandbox-Fault` faults. `bookings()` and `appointments()` list what is
  booked. Nothing waits: a slow answer moves the platform's clock instead.
  To ask it something before the first run, make the platform first:
  `fake_actions.setup(App(), start=NOW)`.
- **Another service.** `fake_actions.destinations = {"api.tables.example.com":
  handler}`, where `handler(request)` returns `(status, body)`. Raising
  `ConnectionError` in a handler is "could not connect", `TimeoutError` "no
  answer in time".

**Making the sandbox fail in a test.** Two ways, both with `fake_sandbox`:

- **The special restaurants** misbehave the same way as the real ones
  (`the-full-house` is always full, `glitch-kitchen` answers a booking with
  503, `tiny-table` takes parties of 2 at most, `slow-burn` takes 12 seconds:
  "Pippa's booking sandbox", above). Use one as the input.
- **A fault on every request**: put a handler in front of the sandbox that
  adds the `X-Sandbox-Fault` header, before the first run:

  ```python
  from pippa_agentapp_sdk.testing import FakeRequest

  def test_a_sandbox_that_is_down_is_said_plainly(fake_actions, fake_sandbox):
      def down(request):
          return fake_sandbox(FakeRequest(request.method, request.url,
                                          {**request.headers, "x-sandbox-fault": "unavailable"}, request.body))

      fake_actions.destinations = {"sandbox.getpippa.ai": down}    # before the first run
      run = fake_actions.run(App(), "tables.book", BOOK, now=NOW, raise_errors=False)
      assert run.status == "failed"
  ```

  `timeout` (no answer in time: `DestinationTimeout`), `error` (500),
  `unavailable` (503), `no_availability` and `flaky` work the same way.

Test at least: the proposal and the card's fields; Confirm (booked once) and
Cancel (nothing sent); the first use (`mode = "none"`: `needs_consent`, then
`decide("always")` and run again); a taken slot; a service that says no; each
missing input. `examples/table_booker/test_table_booker.py` has all of them.
An app that also uses Pippa's AI models passes the `fake_model` fixture as
the model: `fake_model.reply(...)`, then `fake_actions.run(App(), ..., model=fake_model)`.
`fake_model.requests` and `fake_model.progress` then hold that run's model
calls and progress lines (`docs/AI_APPS.md`). A script passed instead
(`model=fake_model.reply(...)`) works too, but keeps its own record.

The fixtures need the SDK, which is not in this repository. Where
`python -c "import pippa_agentapp_sdk"` fails, the tests that use them are
skipped, and the build runs them with the SDK it installs. Never install the
SDK yourself to run them.

What is not real in the fakes: nothing waits, Pippa itself never fails (no
daily quota, no review status, no isolation check), and the cards are data,
not drawn.

---

## Trying it against the real sandbox: `scripts/try_action.py`

Once the tests pass, and where the Pippa SDK is installed (it is not in this
repository), try the app by hand against the real sandbox, from your
computer, with Pippa's cards in the terminal. Where it is not installed,
write the question as a test with `fake_actions`, and the build runs it.

```bash
PIPPA_TRY_NAME="Ada Example" PIPPA_TRY_PHONE="+44 7700 900123" \
python scripts/try_action.py tables.book --input restaurant="Luigi's" \
    --input date=2026-12-12 --input time=19:00 --input party_size=2
```

It plays Pippa by the same rules as the fakes (it uses `FakeActionPlatform`):
it prints the consent card and asks *Always / Just this time / Don't allow*,
takes your details from `PIPPA_TRY_NAME`, `PIPPA_TRY_EMAIL`,
`PIPPA_TRY_PHONE`, `PIPPA_TRY_LOCATION` and `PIPPA_TRY_CALENDAR` (busy times,
a JSON list of `{"start", "end"}`), or asks you to type a missing one on the
card, prints the confirmation card with the exact request, asks
`Confirm? [y/N]`, and only on `y` fills your details into the stored request
and sends it, once, with `Idempotency-Key: pippa-<proposal id>`. Then it
prints the line Pippa would post. Lookups go straight to the real sandbox,
GET only, with none of your details in them; an undeclared host, or a
reference in a lookup, is refused before anything is sent. Each lookup
is listed under the run it came from (the first, or the one after a consent
card). For an app that also uses Pippa's models, each
run's progress lines and model use are printed too. `scripts/try_ai.py`
refuses an app that acts for people and sends you here.

- **Use made-up details.** Set them in your shell for one run. Never put a
  person's details in `.env` or any file: `try_action.py` never reads them
  from one.
- `--mode remember` skips the consent card; `--mode ask` shows the
  confirmation card's *"Shared just this time"*.
- It sends only to Pippa's sandbox. A real service the manifest declares gets
  nothing unless you name it: `--allow-host api.tables.example.com`. Then the
  details really go there when you confirm.
- The sandbox is shared and rate-limited (20 requests a second for everyone):
  never run it in a loop.

---

## Review, and the "Can act on your behalf" badge

An action app is approved only when a reviewer ticks four more checks, on top
of the usual ones (and the four for Pippa's AI models, if it uses them):

| Check | What the reviewer looks for |
|---|---|
| **Scopes are minimal and justified** | every detail is needed by an action that sends it; each `why` is specific and true; no input asks for a detail by another name |
| **Destinations are legitimate** | each host is the service the app names, its `purpose` says so, and the data goes nowhere the person would not expect |
| **The copy is clear** | titles, descriptions and the `irreversible` answer say honestly what happens; `idempotency: honoured` only where the service documents it |
| **The privacy note is present** and plain | it names the details, the service, when, and what is kept |

The reviewer reads your code too. Until approval, only you can use the app to
act (and your testers, while it sends only to the sandbox), and its cards say
*"Not reviewed by Pippa yet."*

An approved action app carries the badge **"Can act on your behalf"** in the
store, and its page lists the details it may ask for (with each `why`), where
it sends them, what it can do (irreversible ones marked) and the privacy note.

---

## A worked example: Table Booker

`examples/table_booker/` is a whole app: `manifest.yaml`, `app.py` and
`test_table_booker.py`. It books a table at one of the sandbox's restaurants,
cancels one, and lists the restaurants in a town or area the person names.
Logic only: no models.

- **Three outcomes.** `tables.book` (inputs `restaurant`, `date`, `time`,
  `party_size`, `notes`, every one `required: false` and checked in code),
  `tables.cancel` (input `reference`) and `tables.near` (input `city`).
- **Two of the person's details**, `name` and `phone`, never seen by the app
  and sent only in a confirmed request; three request details listed for the store page; one
  destination, the sandbox; two irreversible actions, `book_table` and
  `cancel_booking`, both `idempotency: honoured`, both with result pointers.
- **Booking**: it lists the restaurants (`GET /v1/restaurants`) and finds the
  one the person named in its own code, ignoring case, punctuation and a
  leading "the" ("Luigis", "green room"), asks for free times
  (`GET .../availability`), answers with the free ones if the time is taken,
  and otherwise calls `call.data.require("name", "phone")` and proposes
  `book_table` with the two references in the body.
- **Near me**: `GET /v1/restaurants` with `params={"city": call.inputs["city"]}`,
  the town or area the person typed. With none in the message, it asks
  "Which town or area?". It never uses the person's saved town: a lookup
  carries none of their details.
- **Cancelling**: it proposes `cancel_booking` with
  `{"phone": call.data.ref("phone")}`: the sandbox checks the phone number
  the booking was made with.
- **Errors**: a missing input says what to type ("Which day? Say a date, such
  as 2026-12-24."); an unknown restaurant, a party too large or a sandbox that
  is down each have a sentence of their own. Nothing catches `ConsentNeeded`.

To start your own app from it: copy `examples/table_booker/app.py` and
`manifest.yaml` to the top of the repository (replacing the template's), copy
its tests into `test_app.py` and import `App` from `app`, then change the app
id, the name and the author name (CLAUDE.md, step 1) and make it yours.
**Then delete `examples/`**: nothing needs it once you have copied what you
want (the template's own checks skip what it held), and the folder is part of
the package the build uploads, so removing it makes yours smaller.

---

## Checklist

- [ ] All four blocks; `agent_types: [personal]`; no input asks for a detail.
- [ ] Each detail is needed, with a `why` that says who gets it and what for.
- [ ] Every request goes through `call.http.get` or `call.actions.propose`.
- [ ] References everywhere: the app never sees a person's details (no `app_reads`).
- [ ] Nothing catches `ConsentNeeded` (no bare `except:` or `except Exception:`).
- [ ] No payments, anywhere.
- [ ] Each action has a clear title, an honest `irreversible`, and a `result`.
- [ ] A privacy note in plain words that names every detail sent.
- [ ] Nothing logs, stores or returns the person's details.
- [ ] Tests with `fake_actions` and `fake_sandbox`, including the first use,
      Cancel, an expired card and a service that says no.
- [ ] `python scripts/check.py` clean, then tried once with
      `scripts/try_action.py` against the real sandbox.
