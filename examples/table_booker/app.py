"""Table Booker: an example app that acts for people (docs/ACTION_APPS.md).

It books a table at a pretend restaurant in Pippa's booking sandbox, cancels
one, and lists restaurants in a town or area the person names, the way every
app that acts for people works:

  1. It looks things up with `call.http.get`, at a host its manifest declares
     (GET only). A lookup carries none of the person's details: to search
     near someone, the app asks them where (the `city` input) and sends what
     they typed. A `$pippa` reference in a lookup is refused
     (`reference_in_lookup`).
  2. It never sees a person's details, and they only ever leave Pippa inside
     a request the person confirmed on Pippa's card. It asks for them with
     `call.data.require(...)` or `call.data.ref(...)` and gets references
     back (`{"$pippa": "phone"}`), never the values: Pippa fills them in when
     the person confirms. If the person has not said yes yet,
     `ConsentNeeded` goes up to Pippa, which shows its consent card and runs
     the question again. Nothing here catches it.
  3. It proposes the booking with `call.actions.propose(...)`. Nothing is sent
     until the person presses Confirm on Pippa's card; then Pippa sends the
     exact request it stored, once, and tells them how it went from the
     `result` pointers in the manifest. The app is not run again.

Logic only: it uses none of Pippa's AI models.
"""

from __future__ import annotations

import re
from pathlib import Path

from pippa_agentapp_sdk import AgentAppError, Call, Result, load_manifest_file, validate_manifest

MANIFEST_PATH = Path(__file__).with_name("manifest.yaml")

#: The one service this app talks to: exactly the host under `destinations`.
SANDBOX = "https://sandbox.getpippa.ai"

_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_TIME = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
_REFERENCE = re.compile(r"^[A-Z]{3}-[A-Z0-9]{5}$")
#: How many other free times to offer when the one asked for is taken.
OTHER_TIMES = 6
#: How many restaurants in the town or area to list.
NEARBY = 5
_NOT_A_LETTER = re.compile(r"[^a-z0-9]+")


class MissingDetail(AgentAppError):
    """Something the booking needs is not in the message. The sentence says what to type."""

    user_message = "Which restaurant, which day, what time and for how many people?"
    retryable = False


class UnknownRestaurant(AgentAppError):
    user_message = "I couldn't find that restaurant in Pippa's booking sandbox."
    retryable = False


class CannotBook(AgentAppError):
    user_message = "That restaurant can't take that booking."
    retryable = False


class SandboxUnavailable(AgentAppError):
    user_message = "The booking service isn't answering just now. Try again in a moment."
    retryable = True


def _missing(sentence: str) -> MissingDetail:
    error = MissingDetail("an input is missing or unreadable")   # for the logs: never the person's words
    error.user_message = sentence
    return error


#: What the person reads when the sandbox says no to a lookup, by its error code.
REFUSALS = {
    "party_too_large": "That restaurant can't seat that many people at one table.",
    "bad_party_size": "Say how many people the table is for, from 1 upwards.",
    "bad_date": "Pick a day from today up to 60 days ahead.",
}


class App:
    """Books and cancels tables at the sandbox's pretend restaurants."""

    def __init__(self) -> None:
        self._manifest = validate_manifest(load_manifest_file(MANIFEST_PATH))

    @property
    def manifest(self):
        return self._manifest

    def handle(self, call: Call) -> Result:
        if call.outcome_id == "tables.cancel":
            return self._cancel(call)
        if call.outcome_id == "tables.near":
            return self._near(call)
        return self._book(call)

    # ── booking ──────────────────────────────────────────────────────────────

    def _book(self, call: Call) -> Result:
        inputs = call.inputs
        wanted = (inputs.get("restaurant") or "").strip()
        day = (inputs.get("date") or "").strip()
        at = (inputs.get("time") or "").strip()
        party = inputs.get("party_size")
        notes = (inputs.get("notes") or "").strip()
        if not wanted:
            raise _missing("Which restaurant? Name one, such as Luigi's.")
        if not _DATE.match(day):
            raise _missing("Which day? Say a date, such as 2026-12-24.")
        if not _TIME.match(at):
            raise _missing("What time? Say one such as 19:30.")
        if not isinstance(party, int) or isinstance(party, bool) or party < 1:
            raise _missing("How many people is the table for?")

        restaurant = self._find_restaurant(call, wanted)
        answer = call.http.get(
            f"{SANDBOX}/v1/restaurants/{restaurant['id']}/availability",
            params={"date": day, "party_size": party},
        )
        if answer.status == 422:
            error = CannotBook(f"availability refused: {answer.status}")
            error.user_message = REFUSALS.get(_code(answer), CannotBook.user_message)
            raise error
        if not answer.ok:
            raise SandboxUnavailable(f"availability answered {answer.status}")
        free = answer.json().get("slots", [])
        if at not in free:
            others = free[:OTHER_TIMES]
            said = f" Free that day: {', '.join(others)}." if others else " Nothing else is free that day."
            return Result(
                data={"status": "unavailable", "restaurant": restaurant["name"], "free_times": others},
                narrative=f"{restaurant['name']} has no table at {at} on {day}.{said}",
            )

        # References, not values: Pippa fills them in when the booking leaves.
        # ConsentNeeded, if the person has not said yes yet, goes up to Pippa.
        details = call.data.require("name", "phone")
        body = {
            "name": details["name"],
            "phone": details["phone"],
            "party_size": party,
            "date": day,
            "time": at,
        }
        if notes:
            body["notes"] = notes
        call.actions.propose("book_table", path_params={"restaurant_id": restaurant["id"]}, json=body)
        people = "person" if party == 1 else "people"
        return Result(
            data={"status": "waiting_for_confirm", "restaurant": restaurant["name"]},
            narrative=(
                f"{restaurant['name']} has a table for {party} {people} at {at} on {day}. "
                "Press Confirm on the card below to book it: nothing is booked until you do."
            ),
        )

    def _find_restaurant(self, call: Call, wanted: str) -> dict:
        # The sandbox's `q` looks for the words exactly as written, so "Luigis"
        # would not find "Luigi's". The list is short: fetch it and match here,
        # ignoring case, punctuation and a leading "the".
        answer = call.http.get(f"{SANDBOX}/v1/restaurants")
        if not answer.ok:
            raise SandboxUnavailable(f"restaurant list answered {answer.status}")
        restaurants = answer.json().get("restaurants", [])
        key = _plain(wanted)
        exact = [r for r in restaurants if key in (_plain(r.get("id", "")), _plain(r.get("name", "")))]
        partial = [r for r in restaurants if key and key in _plain(r.get("name", ""))]
        found = exact or partial
        if not found:
            error = UnknownRestaurant("no restaurant matched")
            error.user_message = f"I couldn't find a restaurant called {wanted[:60]} in Pippa's booking sandbox."
            raise error
        return found[0]

    # ── restaurants in a town or area the person names ───────────────────────

    def _near(self, call: Call) -> Result:
        # A lookup carries none of the person's details, not even their saved
        # town: the app asks where (the `city` input) and sends what they typed.
        # "restaurants near me" with no place in it gets the question back.
        where = (call.inputs.get("city") or "").strip()
        if not where:
            raise _missing("Which town or area? Say one, such as Brighton or Soho.")
        answer = call.http.get(f"{SANDBOX}/v1/restaurants", params={"city": where[:80]})
        if not answer.ok:
            raise SandboxUnavailable(f"restaurant search answered {answer.status}")
        found = answer.json().get("restaurants", [])[:NEARBY]
        names = [f"{r.get('name', '')} ({r.get('area', '')}, {r.get('cuisine', '')})" for r in found]
        if not names:
            return Result(data={"status": "none_found", "restaurants": []},
                          narrative=f"I couldn't find any of the sandbox's restaurants in {where[:80]}.")
        return Result(
            data={"status": "found", "restaurants": names},
            narrative=f"Restaurants in {where[:80]}: " + "; ".join(names) + ".",
        )

    # ── cancelling ───────────────────────────────────────────────────────────

    def _cancel(self, call: Call) -> Result:
        reference = (call.inputs.get("reference") or "").strip().upper()
        if not _REFERENCE.match(reference):
            raise _missing("Which booking? Give its reference, such as LUI-8F3K2.")
        # A reference with no round trip: whether the person said yes is
        # checked when the proposal reaches Pippa.
        call.actions.propose(
            "cancel_booking",
            path_params={"reference": reference},
            json={"phone": call.data.ref("phone")},
        )
        return Result(
            data={"status": "waiting_for_confirm"},
            narrative=f"Press Confirm on the card below to cancel booking {reference}.",
        )


def _plain(text: str) -> str:
    """A restaurant's name or id as compared: lower case, letters and digits
    only, without a leading "the" ("The Green Room", "the-green-room" and
    "green room" are all "greenroom")."""
    words = [w for w in _NOT_A_LETTER.split(text.casefold().replace("'", "")) if w]
    if len(words) > 1 and words[0] == "the":
        words = words[1:]
    return "".join(words)


def _code(answer) -> str:
    """The sandbox's error code in an answer, or ""."""
    try:
        error = answer.json().get("error", {})
    except ValueError:
        return ""
    return error.get("code", "") if isinstance(error, dict) else ""
