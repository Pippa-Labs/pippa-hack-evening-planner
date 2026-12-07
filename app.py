"""Evening Planner: an example app that acts for people AND uses Pippa's AI models.

docs/ACTION_APPS.md says how an app acts for people; docs/AI_APPS.md how it
uses Pippa's models. This app puts the two together, under one rule:
**the model can only propose.**

A model (`Agent`, on `pippa.small`) plans the evening with three tools:

  * `find_restaurants`: the restaurants in Pippa's booking sandbox that match
    a cuisine, an area or a name (one lookup, matched in code);
  * `check_availability`: the free table times at one restaurant on one day;
  * `propose_booking`: puts ONE table booking on Pippa's confirmation card,
    with `call.actions.propose`. The person confirms it there; nothing is sent
    before that, and the model can never send anything itself.

What the model writes is checked in code before anything is done with it: a
restaurant id must be one the sandbox listed, a date a real day in range, a
time one the sandbox said is free. The model never sees the person's name or
phone number: the booking carries references (`{"$pippa": "phone"}`) that
Pippa fills in on the way out. The facts in `data` (which restaurant, when,
for how many) come from the proposal the code made, never from the model's
words.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pippa_agentapp_sdk import (
    Agent,
    AgentAppError,
    Call,
    InferenceError,
    Manifest,
    Result,
    ToolError,
    load_manifest_file,
    tool,
    validate_manifest,
)

MANIFEST_PATH = Path(__file__).with_name("manifest.yaml")

#: The one service this app talks to: exactly the host under `destinations`.
SANDBOX = "https://sandbox.getpippa.ai"
LONDON = ZoneInfo("Europe/London")
DAYS_AHEAD = 60
#: Seconds kept for the model's answer: no lookup starts with less left.
RESERVE = 10.0
#: The longest restaurant description the model is shown.
DESCRIPTION_CHARS = 120
#: What the person reads under a plan with a booking, added in code, so it is
#: there whatever the model wrote.
CONFIRM_SENTENCE = "Press Confirm on the card below to book the table: nothing is booked until you do."

_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_TIME = re.compile(r"^([01][0-9]|2[0-3]):([03]0)$")
_APOSTROPHES = ("'", chr(0x2019), chr(0x2018))

#: What the model is for, and how to answer. Public, like the whole repository.
INSTRUCTIONS = (
    "You plan an evening out for one person, using the pretend restaurants in Pippa's booking sandbox. "
    "Use find_restaurants to find where to eat, check_availability to find a free table, and propose_booking "
    "to put ONE table booking on Pippa's confirmation card. You never book anything yourself: the person "
    "confirms the booking on the card. Use the day, the time and the number of people the person gave. If "
    "they gave no time, choose an evening time that is free and say so; if they did not say how many people, "
    "book for two and say so; if the time they asked for is taken, propose the nearest free time and say so. "
    "Suggest only places the tools returned; if nothing fits a part of the plan, such as a bar for a drink, "
    "say you could not find one. Answer in at most four short sentences: where, when, for how many, and a "
    "short plan for the evening."
)


class NoEveningGiven(AgentAppError):
    user_message = "What evening would you like? Say where or what you'd like to eat, and which day."
    retryable = False


class App:
    """Plans an evening out and proposes one table booking for the person to confirm."""

    def __init__(self) -> None:
        self._manifest = validate_manifest(load_manifest_file(MANIFEST_PATH))

    @property
    def manifest(self) -> Manifest:
        return self._manifest

    def handle(self, call: Call) -> Result:
        question = (call.inputs.get("question") or "").strip()
        if not question:
            raise NoEveningGiven("no question in the message")

        today = call.context.now.astimezone(LONDON).date()
        listed: dict[str, dict] = {}                     # restaurants the sandbox listed, by id
        free_at: dict[tuple[str, str, int], list[str]] = {}   # free times this run read
        booked: dict = {}                                # the one proposal, once made

        def time_for_a_lookup() -> None:
            if call.ai.seconds_left() < RESERVE:
                raise ToolError("No time is left for another lookup: answer with what you have.")

        def restaurants() -> dict[str, dict]:
            if not listed:
                time_for_a_lookup()
                answer = call.http.get(f"{SANDBOX}/v1/restaurants")
                if not answer.ok:
                    raise ToolError(f"The booking sandbox answered {answer.status}: try again later.")
                for item in answer.json().get("restaurants", []):
                    if isinstance(item, dict) and isinstance(item.get("id"), str):
                        listed[item["id"]] = item
            return listed

        def known(restaurant_id: str) -> dict:
            restaurant = restaurants().get(restaurant_id)
            if restaurant is None:
                raise ToolError(f"There is no restaurant with the id {restaurant_id[:40]!r}: use an id that "
                                "find_restaurants returned.")
            return restaurant

        def checked_day(day: str) -> str:
            # What the model wrote is checked, not trusted.
            if not _DATE.match(day):
                raise ToolError("date must be a day written as YYYY-MM-DD.")
            try:
                wanted = date.fromisoformat(day)
            except ValueError:
                raise ToolError(f"{day} is not a real date.") from None
            if not today <= wanted <= today + timedelta(days=DAYS_AHEAD):
                raise ToolError(f"Tables can be booked from {today.isoformat()} up to {DAYS_AHEAD} days ahead.")
            return day

        def free_times(restaurant: dict, day: str, party_size: int) -> list[str]:
            key = (restaurant["id"], day, party_size)
            if key not in free_at:
                time_for_a_lookup()
                answer = call.http.get(f"{SANDBOX}/v1/restaurants/{restaurant['id']}/availability",
                                       params={"date": day, "party_size": party_size})
                if answer.status == 422 and _code(answer) == "party_too_large":
                    raise ToolError(f"{restaurant['name']} takes parties of at most {restaurant.get('max_party')}.")
                if not answer.ok:
                    raise ToolError(f"The booking sandbox answered {answer.status}: try again later.")
                free_at[key] = [s for s in answer.json().get("slots", []) if isinstance(s, str)]
            return free_at[key]

        @tool
        def find_restaurants(cuisine: str = "", area: str = "", name: str = "") -> list[dict]:
            """Find restaurants in Pippa's booking sandbox. Leave a filter empty to not use it.

            Args:
                cuisine: A kind of food or a dish, such as Italian, vegetarian or ramen, or "".
                area: A neighbourhood or a city, such as Soho or Manchester, or "".
                name: The restaurant's name or part of it, or "".
            """
            call.progress("Looking for somewhere to eat")
            found = [r for r in restaurants().values()
                     if (not name or _matches_name(r, name)) and (not cuisine or _matches_cuisine(r, cuisine))
                     and (not area or _matches_area(r, area))]
            if not found:
                raise ToolError("No restaurant in the sandbox matched. Try fewer filters, or another area.")
            return [{"id": r["id"], "name": r.get("name"), "cuisine": r.get("cuisine"), "area": r.get("area"),
                     "city": r.get("city"), "price_level": r.get("price_level"), "opens": r.get("opens"),
                     "closes": r.get("closes"), "max_party": r.get("max_party"),
                     "description": str(r.get("description", ""))[:DESCRIPTION_CHARS]} for r in found[:8]]

        @tool
        def check_availability(restaurant_id: str, date: str, party_size: int) -> dict:
            """The free table times at one restaurant on one day, for a number of people.

            Args:
                restaurant_id: The restaurant's id, from find_restaurants.
                date: The day, as YYYY-MM-DD.
                party_size: How many people the table is for.
            """
            restaurant = known(restaurant_id)
            day = checked_day(date)
            if not 1 <= party_size <= 20:
                raise ToolError("party_size must be from 1 to 20.")
            call.progress(f"Checking tables at {restaurant['name']}")
            times = free_times(restaurant, day, party_size)
            return {"restaurant": restaurant["name"], "date": day, "party_size": party_size, "free_times": times}

        @tool
        def propose_booking(restaurant_id: str, date: str, time: str, party_size: int) -> dict:
            """Put one table booking on Pippa's confirmation card for the person to confirm. Nothing is booked
            until they press Confirm. Only one booking per question: the time must be one check_availability
            said is free.

            Args:
                restaurant_id: The restaurant's id, from find_restaurants.
                date: The day, as YYYY-MM-DD.
                time: A free time from check_availability, as HH:MM.
                party_size: How many people the table is for.
            """
            if booked:
                raise ToolError("A booking is already waiting for the person's Confirm. Do not propose another: "
                                "answer now.")
            restaurant = known(restaurant_id)
            day = checked_day(date)
            if not 1 <= party_size <= 20:
                raise ToolError("party_size must be from 1 to 20.")
            if not _TIME.match(time):
                raise ToolError("time must be HH:MM, on the hour or the half hour.")
            times = free_times(restaurant, day, party_size)
            if time not in times:
                shown = ", ".join(times[:8]) or "none"
                raise ToolError(f"{time} is not free at {restaurant['name']} on {day}. Free times: {shown}.")
            # References, never values: Pippa fills them in when the booking
            # leaves. ConsentNeeded is not caught: it ends the loop, Pippa shows
            # its consent card, and the question runs again.
            details = call.data.require("name", "phone")
            call.actions.propose(
                "book_table",
                path_params={"restaurant_id": restaurant["id"]},
                json={"name": details["name"], "phone": details["phone"], "party_size": party_size,
                      "date": day, "time": time},
            )
            booked.update(restaurant=restaurant["name"], date=day, time=time, party_size=party_size)
            return {"status": "waiting for the person to press Confirm on Pippa's card",
                    "restaurant": restaurant["name"], "date": day, "time": time, "party_size": party_size}

        call.progress("Planning your evening")
        try:
            result = Agent(call, instructions=INSTRUCTIONS,
                           tools=[find_restaurants, check_availability, propose_booking]).run(
                question, context={"today": today.isoformat(), "weekday": today.strftime("%A")})
            said = " ".join(part for part in (result.user_message, result.text.strip()) if part)
            stopped = result.stopped_by is not None
        except InferenceError as exc:
            # The models failed after the card was made: keep the card and say
            # what was proposed, in code. Before that, the error's own sentence
            # is the answer.
            if not booked:
                raise
            said, stopped = exc.user_message, True

        if booked:
            people = "person" if booked["party_size"] == 1 else "people"
            fact = (f"A table for {booked['party_size']} {people} at {booked['restaurant']} at {booked['time']} on "
                    f"{_pretty(date.fromisoformat(booked['date']))} is ready to book.")
            narrative = " ".join(part for part in (said, fact if fact not in said else "", CONFIRM_SENTENCE) if part)
            return Result(data={"status": "waiting_for_confirm", **booked, "stopped_early": stopped},
                          narrative=narrative)
        return Result(data={"status": "no_booking", "stopped_early": stopped},
                      narrative=said or "I couldn't plan that evening: nothing was booked.")


# ── small helpers ─────────────────────────────────────────────────────────────


def _fold(text: str) -> str:
    text = str(text).casefold()
    for mark in _APOSTROPHES:
        text = text.replace(mark, "")
    words = "".join(ch if ch.isalnum() else " " for ch in text).split()
    if words and words[0] == "the":
        words = words[1:]
    return " ".join(words)


def _contains(haystack: str, needle: str) -> bool:
    return bool(needle) and f" {needle} " in f" {haystack} "


def _matches_name(restaurant: dict, name: str) -> bool:
    folded, own = _fold(name), _fold(restaurant.get("name", ""))
    return folded in (own, _fold(restaurant.get("id", ""))) or _contains(own, folded) or _contains(folded, own)


def _matches_cuisine(restaurant: dict, cuisine: str) -> bool:
    folded = _fold(cuisine)
    words = " ".join(_fold(restaurant.get(key, "")) for key in ("name", "cuisine", "description"))
    return folded == _fold(restaurant.get("cuisine", "")) or _contains(words, folded)


def _matches_area(restaurant: dict, area: str) -> bool:
    return _fold(area) in (_fold(restaurant.get("area", "")), _fold(restaurant.get("city", "")))


def _code(answer) -> str:
    try:
        error = answer.json().get("error", {})
    except (ValueError, AttributeError):
        return ""
    return error.get("code", "") if isinstance(error, dict) else ""


def _pretty(day: date) -> str:
    return f"{day.strftime('%A')} {day.day} {day.strftime('%B')}"
