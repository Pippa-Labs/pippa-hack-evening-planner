"""Tests for the example app that acts for people (docs/ACTION_APPS.md).

They show how to test one: the `fake_actions` fixture (conftest.py) plays
Pippa, with its consent card, the person's details and its confirmation card,
and `fake_sandbox` is Pippa's booking sandbox in this process. No test opens a
socket. When you copy the example to the top of the repository, copy these
tests into test_app.py and change the import.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

sdk = pytest.importorskip("pippa_agentapp_sdk")
if not hasattr(sdk, "SCOPES"):
    pytest.skip(f"the example acts for people, which needs Pippa SDK 0.3.0 or later "
                f"(this one is {getattr(sdk, '__version__', 'older')})", allow_module_level=True)

from examples.table_booker.app import App  # noqa: E402

#: A Friday morning in December. The sandbox takes bookings from today up to
#: 60 days ahead, by the platform's clock, which starts here.
NOW = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
DAY = "2026-12-05"
BOOK = {"restaurant": "Luigi's", "date": DAY, "party_size": 4}


def free_time(fake_actions, fake_sandbox, restaurant="luigis-soho", day=DAY, party=4) -> str:
    """A time the sandbox has free, asked directly (not through the app)."""
    fake_actions.setup(App(), start=NOW)
    answer = fake_sandbox.get(f"/v1/restaurants/{restaurant}/availability",
                              {"date": day, "party_size": party})
    return answer.json()["slots"][0]


def test_it_proposes_a_booking_and_nothing_is_booked_before_confirm(fake_actions, fake_sandbox):
    at = free_time(fake_actions, fake_sandbox)
    run = fake_actions.run(App(), "tables.book", {**BOOK, "time": at}, now=NOW)
    assert run.status == "completed"
    assert run.result.data == {"status": "waiting_for_confirm", "restaurant": "Luigi's"}
    assert "Press Confirm" in run.result.narrative
    assert run.proposal is not None and run.proposal.action == "book_table"
    assert fake_sandbox.bookings() == []          # the card is up; nothing has been sent


def test_confirm_books_it_once_and_pippa_says_so(fake_actions, fake_sandbox):
    at = free_time(fake_actions, fake_sandbox)
    fake_actions.run(App(), "tables.book", {**BOOK, "time": at}, now=NOW)
    done = fake_actions.confirm()
    assert done.state == "succeeded" and done.http_status == 201
    assert done.result_text.startswith(f"Done: Book a table - LUI-")
    assert done.result_text.endswith(f"(Luigi's, {DAY}, {at})")
    [booking] = fake_sandbox.bookings()
    assert booking["time"] == at and booking["party_size"] == 4
    again = fake_actions.confirm()                # a second press sends nothing
    assert not again.executed and len(fake_sandbox.bookings()) == 1


def test_the_card_shows_the_persons_details_filled_in_by_pippa(fake_actions, fake_sandbox):
    at = free_time(fake_actions, fake_sandbox)
    run = fake_actions.run(App(), "tables.book", {**BOOK, "time": at, "notes": "A quiet table"}, now=NOW)
    card = fake_actions.card()
    assert card["title"] == "Book a table" and card["irreversible"] is True
    fields = {field["key"]: field for field in card["fields"]}
    assert fields["restaurant_id"]["value"] == "luigis-soho"
    assert fields["phone"]["label"] == "Your phone number"
    assert fields["phone"]["value"] == fake_actions.profile["phone"]   # Pippa shows it on the card
    assert fields["notes"]["value"] == "A quiet table"
    # Pippa keeps the reference, not the number, and fills it in only on Confirm.
    assert run.proposal.body["phone"] == {"$pippa": "phone"}


def test_the_app_never_sees_the_persons_details(fake_actions, fake_sandbox):
    at = free_time(fake_actions, fake_sandbox)
    run = fake_actions.run(App(), "tables.book", {**BOOK, "time": at}, now=NOW)
    said = repr(run.result) + repr(fake_actions.ops)
    for value in fake_actions.profile.values():
        assert value not in said


def test_the_first_time_pippa_asks_first(fake_actions, fake_sandbox):
    fake_actions.mode = "none"                    # the person has never been asked
    at = free_time(fake_actions, fake_sandbox)
    run = fake_actions.run(App(), "tables.book", {**BOOK, "time": at}, now=NOW)
    assert run.status == "needs_consent" and run.consent.scopes == ("name", "phone")
    assert run.proposal is None
    fake_actions.decide("always")                 # "Always allow for Table Booker"
    run = fake_actions.run(App(), "tables.book", {**BOOK, "time": at}, now=NOW)
    assert run.proposal is not None


def test_dont_allow_shares_nothing(fake_actions, fake_sandbox):
    fake_actions.mode = "none"
    at = free_time(fake_actions, fake_sandbox)
    fake_actions.run(App(), "tables.book", {**BOOK, "time": at}, now=NOW)
    fake_actions.decide("deny")
    assert fake_actions.history == [] and fake_sandbox.bookings() == []


def test_a_taken_time_offers_the_free_ones_and_proposes_nothing(fake_actions, fake_sandbox):
    run = fake_actions.run(App(), "tables.book",
                           {**BOOK, "restaurant": "the-full-house", "time": "19:00"}, now=NOW)
    assert run.result.data["status"] == "unavailable" and run.proposal is None
    assert "Nothing else is free that day." in run.result.narrative


def test_cancel_proposes_a_cancellation(fake_actions, fake_sandbox):
    at = free_time(fake_actions, fake_sandbox)
    fake_actions.run(App(), "tables.book", {**BOOK, "time": at}, now=NOW)
    reference = fake_actions.confirm().response.json()["booking"]["reference"]
    run = fake_actions.run(App(), "tables.cancel", {"reference": reference.lower()}, now=NOW)
    assert run.proposal.action == "cancel_booking"
    done = fake_actions.confirm()
    assert done.state == "succeeded" and done.result_text == f"Done: Cancel a booking - {reference} (cancelled)"


def test_a_card_left_too_long_expires_and_sends_nothing(fake_actions, fake_sandbox):
    at = free_time(fake_actions, fake_sandbox)
    fake_actions.run(App(), "tables.book", {**BOOK, "time": at}, now=NOW)
    fake_actions.advance(301)                     # five minutes and a second
    assert fake_actions.confirm().state == "expired"
    assert fake_sandbox.bookings() == []


def test_a_table_taken_before_confirm_fails_and_is_not_tried_again(fake_actions, fake_sandbox):
    at = free_time(fake_actions, fake_sandbox)
    fake_actions.run(App(), "tables.book", {**BOOK, "time": at}, now=NOW)
    somebody_else = fake_sandbox.post("/v1/restaurants/luigis-soho/bookings", {
        "name": "Somebody Else", "phone": "+44 7700 900999", "party_size": 4, "date": DAY, "time": at})
    assert somebody_else.status == 201
    done = fake_actions.confirm()
    assert done.state == "failed" and done.http_status == 409 and done.attempts == 1
    assert done.result_text == ('Table Booker couldn\'t complete "Book a table": the service said no (409). '
                                "Nothing else was done.")


@pytest.mark.parametrize("inputs, said", [
    ({"date": DAY, "time": "19:00", "party_size": 2}, "Which restaurant?"),
    ({"restaurant": "Luigi's", "time": "19:00", "party_size": 2}, "Which day?"),
    ({"restaurant": "Luigi's", "date": DAY, "party_size": 2}, "What time?"),
    ({"restaurant": "Luigi's", "date": DAY, "time": "19:00"}, "How many people"),
])
def test_a_missing_input_says_what_to_type(fake_actions, inputs, said):
    with pytest.raises(sdk.AgentAppError) as raised:
        fake_actions.run(App(), "tables.book", inputs, now=NOW)
    assert raised.value.user_message.startswith(said)
    assert fake_actions.ops == []                 # nothing was looked up or asked for


def test_an_unknown_restaurant_is_said_plainly(fake_actions):
    with pytest.raises(sdk.AgentAppError) as raised:
        fake_actions.run(App(), "tables.book", {**BOOK, "restaurant": "Nowhere Grill", "time": "19:00"},
                         now=NOW)
    assert raised.value.user_message == "I couldn't find a restaurant called Nowhere Grill in Pippa's booking sandbox."


def test_a_name_written_loosely_still_finds_the_restaurant(fake_actions, fake_sandbox):
    # "Luigis" and "green room": the app matches names itself, ignoring case,
    # punctuation and a leading "the" (the sandbox's `q` would not find them).
    at = free_time(fake_actions, fake_sandbox)
    run = fake_actions.run(App(), "tables.book", {**BOOK, "restaurant": "luigis", "time": at}, now=NOW)
    assert run.result.data["restaurant"] == "Luigi's"
    green = free_time(fake_actions, fake_sandbox, restaurant="the-green-room")
    run = fake_actions.run(App(), "tables.book", {**BOOK, "restaurant": "green room", "time": green}, now=NOW)
    assert run.result.data["restaurant"] == "The Green Room"


def test_it_searches_the_town_the_person_names(fake_actions, fake_sandbox):
    # A lookup carries none of the person's details: the app sends the town
    # the person typed, so no consent card is needed and nothing is shared.
    fake_actions.mode = "none"                    # never asked: a search needs no consent
    run = fake_actions.run(App(), "tables.near", {"city": "Brighton"}, now=NOW)
    assert run.status == "completed" and run.result.data["status"] == "found"
    assert run.result.data["restaurants"] == ["Harbour Fish (The Lanes, Seafood)"]
    assert run.result.narrative.startswith("Restaurants in Brighton: ")
    assert fake_actions.history == []             # nothing of the person's was shared


def test_near_me_without_a_place_asks_where(fake_actions):
    with pytest.raises(sdk.AgentAppError) as raised:
        fake_actions.run(App(), "tables.near", {"city": ""}, now=NOW)
    assert raised.value.user_message.startswith("Which town or area?")
    assert fake_actions.ops == []                 # nothing was looked up


def test_a_lookup_never_carries_a_reference(fake_actions, fake_sandbox):
    # Your app never sees a person's details, and they only ever leave Pippa
    # inside a request the person confirmed on Pippa's card: a `$pippa`
    # reference in a lookup is refused before anything is sent.
    class NearMe(App):
        def handle(self, call):
            return call.http.get("https://sandbox.getpippa.ai/v1/restaurants",
                                 params={"city": call.data.ref("phone")})

    with pytest.raises(sdk.RequestNotAllowed) as raised:
        fake_actions.run(NearMe(), "tables.near", {"city": "Brighton"}, now=NOW)
    assert raised.value.detail == "reference_in_lookup"
    assert fake_actions.ops == [] and fake_actions.history == []


def test_every_request_went_only_to_the_declared_host(fake_actions, fake_sandbox):
    at = free_time(fake_actions, fake_sandbox)
    fake_actions.run(App(), "tables.book", {**BOOK, "time": at}, now=NOW)
    fake_actions.confirm()
    assert {lookup["host"] for lookup in fake_actions.lookups} == {"sandbox.getpippa.ai"}
    assert fake_actions.blocked == []
