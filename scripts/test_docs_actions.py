"""Tests for the template's own docs about apps that act for people: that they
say what the SDK and Pippa really do, and that they carry the rules that keep
the person's details safe.

NOT a test of your app, and it never runs in your repository: it checks the
template's docs, and in a builder's repository the docs are theirs to change.
It runs only in Pippa-Labs/pippa-hack-template and pippa-hack-template-public
(or anywhere with PIPPA_TEMPLATE_DOCS_TESTS=1).

The sentences a person can be shown are the SDK's own (pippa_agentapp_sdk
0.3.0, errors.py) and Pippa's (DESIGN section 14). Each is pinned here, and
when the SDK is installed it is also read from the SDK, so a change there
fails here until every doc that quotes it changes too.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_docs_ai as docs  # noqa: E402  (the same reading helpers, the same rule for when to run)

ROOT = docs.ROOT
pytestmark = docs.pytestmark

# ── What the SDK and Pippa say (pinned) ──────────────────────────────────────

#: errors.ACTION_SENTENCES, for the errors an app meets.
ACTION_SENTENCES = {
    "scope_not_declared": "This app asked for a detail it didn't declare, so Pippa refused.",
    "scope_is_an_input": "This app asked for one of your details in a way Pippa doesn't allow.",
    "destination_not_declared": "This app tried to contact a service it didn't declare, so Pippa blocked it.",
    "destination_timeout": "The service this app uses took too long to answer. Try again in a moment.",
    "destination_unreachable": "This app couldn't reach the service it uses just now. Try again in a moment.",
    "action_not_declared": "This app tried to do something it didn't declare, so Pippa refused.",
    "undeclared_data": ("This app tried to send one of your details where it didn't say it would, so Pippa "
                        "blocked it."),
    "one_proposal_per_run": "This app can ask you to confirm only one thing at a time.",
    "payment_data_refused": "This app tried to send payment details, which Pippa doesn't allow.",
    "bad_request": "This app tried to send a request Pippa doesn't allow.",
    "actions_off": "This app can't act for you right now. Try again later.",
    "actions_paused": "This app's actions are paused right now.",
    "limit_reached": "This app stopped before finishing: it made too many requests for one question.",
    "egress_quota": "This app has made too many requests today. Try again tomorrow.",
}
#: DESIGN section 14, with the worked example's name and its first action.
PIPPA_SENTENCES = (
    "OK — I didn't share anything with Table Booker.",
    "This request expired. Nothing was shared.",
    "Table Booker keeps asking for more details, so I stopped. Nothing was shared.",
    "Cancelled. Nothing was sent.",
    "This request expired. Nothing was sent.",
    "Replaced by a newer request.",
    'Done: Table Booker completed "Book a table".',
    'Table Booker couldn\'t complete "Book a table": the service said no (409). Nothing else was done.',
    'I couldn\'t confirm whether "Book a table" went through. Check with the service before trying again.',
    "Table Booker can't act for you right now. Try again later.",
    "Table Booker's actions are paused right now.",
    "Table Booker can't act for you yet: it isn't set up safely. Its builder has been told.",
    "Use the Confirm button on the card above — I never confirm from a typed message.",
    "Payments aren't supported yet: an app can't take payments or ask for payment details. Remove 'x'.",
    "Not reviewed by Pippa yet.",
)
#: scopes.SCOPES: id, kind and the label people see.
SCOPES = {
    "name": ("profile", "Your name"),
    "email": ("profile", "Your email address"),
    "phone": ("profile", "Your phone number"),
    "location": ("profile", "Your town or area"),
    "calendar_availability": ("profile", "When you're busy (next 14 days, times only)"),
    "party_size": ("request", "Number of people"),
    "date_time": ("request", "Date and time"),
    "notes": ("request", "Notes"),
}


def sdk():
    """The installed SDK, if it knows apps that act for people, or None."""
    try:
        import pippa_agentapp_sdk
    except ImportError:
        return None
    return pippa_agentapp_sdk if hasattr(pippa_agentapp_sdk, "SCOPES") else None


def guide() -> str:
    return docs._plain(docs._read("docs/ACTION_APPS.md"))


def claude_action_rules() -> str:
    return docs._section("CLAUDE.md", f"{docs.NL}## Apps that act for people{docs.NL}", r"^## |^---")


def test_the_pins_are_the_installed_sdks_own():
    found = sdk()
    if found is None:
        pytest.skip("the Pippa SDK 0.3.0 is not installed here; the pins stand alone")
    from pippa_agentapp_sdk import errors

    assert {code: errors.ACTION_SENTENCES[code] for code in ACTION_SENTENCES} == ACTION_SENTENCES
    assert {scope.id: (scope.kind, scope.label) for scope in found.SCOPES.values()} == SCOPES
    assert found.ConsentNeeded.user_message == "This app needs your OK before it can use your details."


# ── docs/ACTION_APPS.md ──────────────────────────────────────────────────────

#: The parts the brief asks for, and the sections other files point at by name.
SECTIONS = (
    "What an action app is, and when to make one",
    "How it works for the person",
    "The four blocks, field by field",
    "The details Pippa can share",
    "Keep the list short",
    "What Pippa enforces",
    "Result pointers",
    "Idempotency-Key and idempotency: honoured",
    "When Pippa says no: the errors",
    "The privacy note",
    "Pippa's booking sandbox",
    "Testing without a network",
    "Trying it against the real sandbox: scripts/try_action.py",
    "Review, and the \"Can act on your behalf\" badge",
    "A worked example: Table Booker",
)


@pytest.mark.parametrize("section", SECTIONS)
def test_the_guide_has_every_part(section):
    headings = [docs._plain(line.lstrip("#")) for line in docs._read("docs/ACTION_APPS.md").splitlines()
                if line.startswith("## ") or line.startswith("### ")]
    assert section in headings


def test_every_section_another_file_names_is_in_the_guide():
    named = set()
    for name in ("scripts/check.py", "CLAUDE.md", "conftest.py"):
        named.update(re.findall(r'ACTION(?:_APPS\.md|_DOC)\}?, "([^"]+)"', docs._read(name)))
    assert named, "check.py no longer points at a section of docs/ACTION_APPS.md"
    headings = docs._read("docs/ACTION_APPS.md")
    missing = [section for section in named if section not in docs._plain(headings)]
    assert not missing, f"named but not in docs/ACTION_APPS.md: {missing}"


def test_the_guide_quotes_every_sentence_an_action_app_can_show_a_person():
    missing = docs._missing(guide(), [*ACTION_SENTENCES.values(), *PIPPA_SENTENCES[:-2]])
    assert not missing, f"docs/ACTION_APPS.md does not quote: {missing}"


def test_the_guide_quotes_pippas_payments_refusal_and_the_unreviewed_line():
    text = guide()
    assert "Payments aren't supported yet: an app can't take payments or ask for payment details. Remove 'x'." in text
    assert "Not reviewed by Pippa yet." in text


def test_the_guide_lists_every_detail_with_its_kind_and_label():
    text = guide()
    for scope, (kind, label) in SCOPES.items():
        assert f"| {scope} | {kind} | {label} |" in text, scope


#: What the brief asks the guide to say, as it says it.
PROMISES = {
    "consent buttons": "Always allow for Table Booker",
    "just this time": "Just this time",
    "dont allow": "Don't allow",
    "consent expiry": "A consent card expires after 15 minutes",
    "card expiry": "a card expires after five minutes",
    "every action confirmed": "Every action has this card, every time",
    "references": "Pippa puts the value in when a request leaves, only in an action that sends it",
    "no comparison": "Pippa never compares what your app wrote with the person's details",
    "get only": "Lookups are GET only, to declared hosts.",
    "isolated": "An action app runs where it has no internet at all",
    "no payments": "No payments.",
    "models propose": "Apps with models only propose.",
    "idempotency key": "the header Idempotency-Key: pippa-",
    "honoured": "only for an action that says idempotency: honoured",
    "badge": "Can act on your behalf",
    "never sees": "Your app never sees a person's details: Pippa fills the references.",
    "no app_reads": "app_reads is not supported: Pippa fills your app's references; your app never sees the value",
    "only on confirm": ("Your app never sees a person's details, and they only ever leave Pippa inside a "
                        "request the person confirmed on Pippa's card."),
    "ask where": "To search near someone, ask them where (an input), or let them type it.",
    "reference in lookup": "reference_in_lookup",
    "filled at confirm": "it fills the person's details in only when they press Confirm",
    "invisible": "invisible_characters",
    "bad header": "bad_header",
    "url characters": "url_characters",
    "shared just this time": "lists those details under \"Shared just this time\"",
    "consent signal": "It is deliberately not an ActionError",
    "sandbox faults": "Making the sandbox fail in a test.",
    "live state": "profile, mode and granted are live",
    "fake_model": "fake_model.requests and fake_model.progress then hold that run's model",
    "delete examples": "Then delete examples/",
    "thirty seconds": "30 seconds for the whole run of an action app without models",
    "personal": "agent_types is exactly [personal].",
    "inputs": "No input asks for the person's details.",
    "never catch": "Never catch it",
    "try_action": "only on y fills your details into the stored request and sends it, once, with Idempotency-Key: pippa-",
    "review checks": "Scopes are minimal and justified",
}


@pytest.mark.parametrize("name", sorted(PROMISES))
def test_the_guide_says_it(name):
    assert PROMISES[name] in guide(), f"docs/ACTION_APPS.md no longer says: {name}"


def test_the_sandbox_places_in_the_guide_are_the_sandboxs():
    found = sdk()
    if found is None:
        pytest.skip("needs the Pippa SDK 0.3.0, which the build installs")
    from pippa_agentapp_sdk import fake_sandbox

    named = set(re.findall(r"`([a-z]+(?:-[a-z]+)+)`", docs._raw_section(
        "docs/ACTION_APPS.md", "## Pippa's booking sandbox", r"^## ")))
    places = set(fake_sandbox.RESTAURANTS) | set(fake_sandbox.PROVIDERS)
    assert named and named <= places, named - places


def test_no_example_in_the_guide_reaches_for_the_network_itself():
    for block in docs._code_blocks(docs._read("docs/ACTION_APPS.md")):
        assert "urllib" not in block and "requests." not in block and "socket" not in block, block[:80]
        assert "except ConsentNeeded" not in block, block[:80]


# ── CLAUDE.md ────────────────────────────────────────────────────────────────

#: The rules every app that acts for people follows, as CLAUDE.md says them.
CLAUDE_RULES = {
    "guide first": "Read docs/ACTION_APPS.md before you write one",
    "never store": "Never store a person's details.",
    "never log": "Never log them.",
    "call.data": "Ask for details with call.data, and pass references.",
    "never sees": "Your app never sees a person's details: Pippa fills the references.",
    "only on confirm": ("Your app never sees a person's details, and they only ever leave Pippa inside a "
                        "request the person confirmed on Pippa's card."),
    "ask where": "To search near someone, ask them where (an input), or let them type it.",
    "no app_reads": "There is no app_reads",
    "consent passes": "It is not an ActionError (nor an AgentAppError), so except ActionError: and",
    "card shows": "Send only what the card can show.",
    "http and propose": ("All HTTP goes through call.http.get; every change is a declared action, "
                         "proposed with call.actions.propose."),
    "consent": "Never catch ConsentNeeded.",
    "payments": "No payments.",
    "minimal": "Keep the scopes minimal, each with a specific why.",
    "privacy note": "Write the privacy note in plain words",
    "ai proposes": "An AI app's Agent tool may only propose.",
    "fakes": "Test with FakeActionPlatform and FakeBookingSandbox",
}


@pytest.mark.parametrize("rule", sorted(CLAUDE_RULES))
def test_claude_md_has_the_rules_for_apps_that_act_for_people(rule):
    assert CLAUDE_RULES[rule] in claude_action_rules(), f"CLAUDE.md no longer says: {rule}"


def test_claude_md_points_at_the_guide_and_the_example():
    text = docs._plain(docs._read("CLAUDE.md"))
    assert "docs/ACTION_APPS.md — read this before writing any app that acts for people" in text
    assert "examples/table_booker/test_table_booker.py has every test such an app needs" in text
    assert "call.data, call.http, call.actions" in text


# ── manifest.yaml and the example ────────────────────────────────────────────


def commented_action_example() -> str:
    lines = docs._read("manifest.yaml").splitlines()
    start = next(i for i, line in enumerate(lines) if "Acting for people" in line)
    block = []
    for line in lines[start + 1:]:
        if line.startswith("# ──"):
            break
        if line.startswith("#   "):
            block.append(line[4:])
    return "\n".join(block)


def test_the_manifests_commented_example_is_one_pippa_would_register():
    yaml = pytest.importorskip("yaml")
    example = yaml.safe_load(commented_action_example())
    assert sorted(example) == ["actions", "data_scopes", "destinations", "privacy_note"]
    found = sdk()
    if found is not None:
        own = yaml.safe_load(docs._read("manifest.yaml"))
        own.update(example, app_author_name="Tidewatcher")
        assert found.validate_manifest(own).uses_actions


def test_the_example_app_is_one_pippa_would_register_with_nothing_to_send_back():
    found = sdk()
    if found is None:
        pytest.skip("needs the Pippa SDK 0.3.0, which the build installs")
    yaml = pytest.importorskip("yaml")
    import check

    data = yaml.safe_load(docs._read("examples/table_booker/manifest.yaml"))
    manifest = found.validate_manifest(data)
    assert manifest.action_ids == ("book_table", "cancel_booking")
    assert " by " not in f" {manifest.summary} ".lower()
    assert check.action_policy_warnings(data, found) == []


def test_no_lookup_in_the_docs_or_the_example_carries_a_reference():
    """Re-verification round 1 (A5.1): a `$pippa` reference is allowed only in
    a proposal, so no example anywhere puts one in a lookup."""
    lookup_with_ref = re.compile(r"http\.get\([^)]*(data\.ref\(|data\.require\(|\$pippa)", re.S)
    for path in ("docs/ACTION_APPS.md", "CLAUDE.md", "examples/table_booker/app.py",
                 "examples/table_booker/test_table_booker.py"):
        text = docs._read(path)
        for match in lookup_with_ref.finditer(text):
            # Only where the text shows it being refused.
            assert "reference_in_lookup" in text[match.end():match.end() + 400], (path, match.group(0)[:80])


def test_the_example_never_reaches_for_the_network_or_catches_consent():
    source = docs._read("examples/table_booker/app.py")
    assert "urllib" not in source and "socket" not in source
    assert not re.search(r"except\s*(\(|Exception|:|.*ConsentNeeded)", source)


def test_the_how_it_works_doc_says_an_action_app_has_no_internet():
    assert "docs/ACTION_APPS.md" in docs._read("docs/HOW_PIPPA_APPS_WORK.md")
