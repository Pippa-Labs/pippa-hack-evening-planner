"""Tests for what scripts/check.py says about an app that acts for people.

NOT a test of your app, and not a file you need to touch. It covers the
checker that ships with the template, which is why it lives next to it.

The FAILs use the installed SDK's own validator, as Pippa does when the app is
pushed, so these tests take every rule and sentence that is the SDK's from the
SDK. The warnings are this file's own: what a reviewer is likely to send back.
"""

from __future__ import annotations

import copy
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "table_booker" / "manifest.yaml"
GUIDE = 'docs/ACTION_APPS.md, "The four blocks, field by field", has the rules.'


def sdk_with_actions():
    sdk = pytest.importorskip("pippa_agentapp_sdk")
    if not hasattr(sdk, "SCOPES"):
        pytest.skip("the Pippa SDK installed here predates apps that act for people")
    return sdk


def example(**changes) -> dict:
    """The example table booker's manifest, with top-level keys replaced."""
    yaml = pytest.importorskip("yaml")
    if not EXAMPLE.is_file():
        pytest.skip("examples/table_booker is not in this repository, so there is no example app to test with")
    data = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    data.update(copy.deepcopy(changes))
    return {key: value for key, value in data.items() if value is not None}


def messages(found) -> list[str]:
    return [message for message, _ in found]


# ── Which apps the checks are for ────────────────────────────────────────────

def test_the_blocks_are_found_by_presence_in_order():
    assert check.action_blocks_present({"privacy_note": "", "actions": None}) == ["actions", "privacy_note"]
    assert check.action_blocks_present({"app": {}}) == []
    assert check.action_blocks_present(None) == []


def test_an_app_without_the_blocks_gets_nothing_at_all():
    sdk = sdk_with_actions()
    plain = example(data_scopes=None, destinations=None, actions=None, privacy_note=None)
    assert check.actions_sdk_problem(plain, sdk) is None
    assert check.action_policy_warnings(plain, sdk) == []


def test_the_example_app_has_nothing_a_reviewer_would_send_back():
    sdk = sdk_with_actions()
    assert check.action_policy_warnings(example(), sdk) == []
    manifest = check.check_manifest(example(), sdk)
    assert check.action_summary(manifest, sdk) == (
        "the app acts for people: it may use your name, your phone number; it sends only to "
        'sandbox.getpippa.ai; the person confirms each of "Book a table", "Cancel a booking" on Pippa\'s card'
    )


# ── An SDK too old to read the blocks ────────────────────────────────────────

def test_an_sdk_too_old_for_the_blocks_fails_naming_them_and_its_version():
    old = types.SimpleNamespace(__version__="0.2.0")
    problem, fix = check.actions_sdk_problem(example(), old)
    assert problem == ("manifest.yaml declares data_scopes, destinations, actions, privacy_note, but the "
                       "Pippa SDK installed here is 0.2.0: apps that act for people need SDK 0.3.0 or newer")
    assert "ask an organiser" in fix
    assert check.action_policy_warnings(example(), old) == []


def test_an_sdk_that_knows_the_blocks_leaves_them_to_its_validator():
    assert check.actions_sdk_problem(example(), sdk_with_actions()) is None


# ── The fix printed under a refusal ──────────────────────────────────────────

def test_a_refused_block_points_at_the_guide_and_a_payment_at_the_rule():
    sdk = sdk_with_actions()
    with pytest.raises(sdk.ManifestError) as refused:
        check.check_manifest(example(privacy_note="Too short."), sdk)
    assert refused.value.reason == "actions_invalid"
    assert check.action_error_fix(refused.value) == GUIDE
    scopes = example()["data_scopes"] + [{"id": "card_number", "why": "To pay for the table."}]
    with pytest.raises(sdk.ManifestError) as refused:
        check.check_manifest(example(data_scopes=scopes), sdk)
    assert str(refused.value) == ("Payments aren't supported yet: an app can't take payments or ask for "
                                  "payment details. Remove 'card_number'.")
    assert "payment service in this version of Pippa" in check.action_error_fix(refused.value)
    assert check.action_error_fix(ValueError("anything else")) == ""


# ── The warnings ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("scope, why", [
    ("phone", "Needed for the app to work."),
    ("name", "Required to provide the service."),
    ("email", "We need your email address."),
    ("phone", "   "),
])
def test_a_why_that_would_fit_any_app_is_vague(scope, why):
    assert check.vague_why(scope, why)


@pytest.mark.parametrize("scope, why", [
    ("phone", "The restaurant calls this number if your booking changes."),
    ("name", "The restaurant needs a name for the booking."),
    ("location", "To find restaurants near you."),
    ("party_size", "To book a table of the right size."),
])
def test_a_why_that_says_who_and_what_for_is_not(scope, why):
    assert not check.vague_why(scope, why)


def test_a_vague_why_is_warned_about_naming_the_detail():
    sdk = sdk_with_actions()
    scopes = copy.deepcopy(example()["data_scopes"])
    scopes[1]["why"] = "Needed for the app to work."
    found = messages(check.action_policy_warnings(example(data_scopes=scopes), sdk))
    assert found == ["data_scopes phone: its why does not say what the app does with it"]


def test_more_than_three_of_the_persons_details_is_warned_about():
    sdk = sdk_with_actions()
    scopes = example()["data_scopes"] + [
        {"id": "location", "why": "The restaurant sends offers for your area."},
        {"id": "email", "why": "The restaurant emails the booking confirmation."},
    ]
    found = messages(check.action_policy_warnings(example(data_scopes=scopes), sdk))
    assert found == ["data_scopes asks for 4 of the person's details (name, phone, location, email); "
                     "most apps need 3 or fewer"]


def test_a_destination_that_is_not_the_sandbox_is_warned_about():
    sdk = sdk_with_actions()
    destinations = example()["destinations"] + [
        {"host": "api.tables.example.com", "purpose": "A booking service for real restaurants."}]
    found = check.action_policy_warnings(example(destinations=destinations), sdk)
    assert messages(found) == ["destinations: api.tables.example.com is a real service, not Pippa's "
                               "booking sandbox"]
    assert "only you can\nuse it to act" in found[0][1]


def test_an_action_with_no_result_pointer_is_warned_about():
    sdk = sdk_with_actions()
    actions = copy.deepcopy(example()["actions"])
    del actions[1]["result"]
    found = check.action_policy_warnings(example(actions=actions), sdk)
    assert messages(found) == ['actions cancel_booking: no result pointer, so after it works Pippa can only '
                               'say "Done: <app> completed "Cancel a booking"."']
    assert "reference: /booking/reference" in found[0][1]


def test_a_missing_or_silent_privacy_note_is_warned_about():
    sdk = sdk_with_actions()
    assert messages(check.action_policy_warnings(example(privacy_note=""), sdk)) == [
        "privacy_note is missing: Pippa refuses an app that acts for people without one"]
    silent = ("Table Booker books tables at pretend restaurants when you confirm. It keeps nothing at all, "
              "and Pippa holds everything.")
    assert messages(check.action_policy_warnings(example(privacy_note=silent), sdk)) == [
        "privacy_note does not say that the app sends your name, your phone number"]


# ── main(), as the build runs it ─────────────────────────────────────────────

PLAIN_APP = "class App:\n    def handle(self, call):\n        return None\n"


@pytest.fixture
def run_check(tmp_path, monkeypatch, capsys):
    """Run check.main() on an app made of `manifest` (a mapping), with git and
    pytest replaced by a stand-in that succeeds and says nothing: (exit
    status, everything printed)."""
    yaml = pytest.importorskip("yaml")
    sdk_with_actions()
    for name in ("GREEN", "RED", "YELLOW", "PLAIN"):
        monkeypatch.setattr(check, name, "")
    monkeypatch.setattr(check, "ROOT", tmp_path)
    monkeypatch.setattr(check, "warnings", [])
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(
        check.subprocess, "run",
        lambda args, *a, **k: check.subprocess.CompletedProcess(args, 0, stdout=b"", stderr=b""),
    )
    before = sys.modules.pop("app", None)

    def run(manifest: dict):
        (tmp_path / "manifest.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
        (tmp_path / "app.py").write_text(PLAIN_APP, encoding="utf-8")
        sys.modules.pop("app", None)
        status = check.main()
        return status, capsys.readouterr().out

    yield run
    sys.modules.pop("app", None)
    if before is not None:
        sys.modules["app"] = before


def test_main_passes_the_example_with_one_line_saying_what_it_does(run_check):
    status, printed = run_check(example())
    assert status == 0, printed
    assert "  OK  the app acts for people: it may use your name, your phone number;" in printed
    assert "WARN" not in printed and "Ready to push." in printed


def test_main_fails_a_wrong_block_with_the_sdks_sentence_and_the_guide(run_check):
    actions = copy.deepcopy(example()["actions"])
    actions[0]["method"] = "GET"
    status, printed = run_check(example(actions=actions))
    assert status == 1
    assert " FAIL manifest.yaml is not valid: actions[0].method: GET is a lookup, not an action" in printed
    assert f"       {GUIDE}" in printed


def test_main_fails_app_reads_with_the_sdks_sentence_and_what_to_do(run_check):
    # Security review 1 (A4.1): an app never sees a person's details, not even its town.
    scopes = copy.deepcopy(example()["data_scopes"]) + [
        {"id": "location", "why": "To find restaurants near you.", "app_reads": True}]
    status, printed = run_check(example(data_scopes=scopes))
    assert status == 1
    assert ("app_reads is not supported: Pippa fills your app's references; your app never sees the value"
            in printed)
    assert "Remove app_reads." in printed and "call.data.ref('phone')" in printed
    # Re-verification round 1 (A5.1): a lookup carries none of the person's details.
    assert "ask them where (an input)" in printed


def test_main_fails_any_payment(run_check):
    actions = copy.deepcopy(example()["actions"])
    actions[0]["takes_payment"] = True
    status, printed = run_check(example(actions=actions))
    assert status == 1
    assert "Payments aren't supported yet" in printed and "Remove 'takes_payment'." in printed


def test_main_fails_the_blocks_on_an_sdk_too_old_for_them(run_check, monkeypatch):
    sdk = sdk_with_actions()
    monkeypatch.delattr(sdk, "SCOPES")
    status, printed = run_check(example())
    assert status == 1
    assert "apps that act for people need SDK 0.3.0 or newer" in printed


def test_main_warns_but_passes_what_a_reviewer_would_send_back(run_check):
    destinations = example()["destinations"] + [
        {"host": "api.tables.example.com", "purpose": "A booking service for real restaurants."}]
    status, printed = run_check(example(destinations=destinations))
    assert status == 0, printed
    assert " WARN destinations: api.tables.example.com is a real service" in printed


def test_main_says_nothing_about_acting_for_people_to_any_other_app(run_check):
    status, printed = run_check(example(data_scopes=None, destinations=None, actions=None, privacy_note=None))
    assert status == 0, printed
    assert "acts for people" not in printed and "WARN" not in printed
