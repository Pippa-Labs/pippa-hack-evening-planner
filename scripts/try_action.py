"""Try your app that acts for people against Pippa's REAL booking sandbox.

NOT A BUILDER TASK, and never deployed: nothing in `scripts/` is. It is for an
app that declares `data_scopes`, `destinations`, `actions` and `privacy_note`
in manifest.yaml (docs/ACTION_APPS.md). It needs the Pippa SDK, which is not
in this repository, so it runs only where the SDK is already installed
(`python -c "import pippa_agentapp_sdk"` works). Where it is not, write the
question as a test with the `fake_actions` fixture, and the build runs it.
Where it is, Claude Code runs it like this:

    python scripts/try_action.py tables.book --input restaurant="Luigi's" \
        --input date=2026-12-24 --input time=19:00 --input party_size=2

It runs one outcome through the SDK's runner, with this script playing Pippa
in the terminal, by the same rules as `pippa_agentapp_sdk.testing`'s
`FakeActionPlatform` (it is one):

  * **The person's details** come from the environment: `PIPPA_TRY_NAME`,
    `PIPPA_TRY_EMAIL`, `PIPPA_TRY_PHONE`, `PIPPA_TRY_LOCATION` and
    `PIPPA_TRY_CALENDAR` (their busy times, a JSON list of `{"start", "end"}`),
    set in your shell for one run. Only the ones the manifest declares are
    read, never from `.env` or any other file. One the app needs and the
    environment does not have is asked for on the consent card, as Pippa asks
    for it. Use made-up details: the sandbox is a test service. The app never
    sees any of them: it gets references, and Pippa fills them in only when
    you answer `y` on the confirmation card. A lookup carries none of them (a
    reference in one is refused, `reference_in_lookup`).
  * **The consent card.** With `--mode none` (the default: the first time a
    person uses the app) any use of a detail ends the run needing consent;
    the card is printed and you answer it: Always allow, Just this time or
    Don't allow. Then the same question runs again, as in Pippa.
    `--mode remember` starts as if they had pressed Always allow, `--mode ask`
    as if they had chosen to be asked every time.
  * **Lookups** (`call.http.get`) go to the real sandbox at once: GET only,
    to a host the manifest declares, written exactly as declared, by the
    same rules as Pippa's, and with none of the person's details in them. A
    redirect is never followed. The app reads each answer exactly as the
    service gave it. Each lookup is listed under the run it came from: the
    first, or the one after a consent card.
  * **The confirmation card.** A proposal (`call.actions.propose`) is printed
    as Pippa's card shows it: the fields, with the details Pippa filled in,
    and the exact request. Nothing is sent until you answer `y`. Then the
    stored request is sent once, with `Idempotency-Key: pippa-<proposal id>`,
    tried again with the same key only as Pippa would, and the line Pippa
    posts is printed. A card left more than five minutes expires.

It sends only to Pippa's sandbox (sandbox.getpippa.ai). A request to any other
host the manifest declares is not sent, and the app sees the host as
unreachable, unless you name it with `--allow-host HOST`: then the person's
details really go to that service when you confirm. The network is used here
and nowhere else: the tests never open a socket.

An app that also uses Pippa's AI models gets a scripted model, as in
`scripts/try_ai.py` (`--reply`, `--replies FILE`); with neither, every model
call is answered with the last thing the app said to it. Each run's progress
lines and model use are printed, as try_ai.py prints them.

Text the app wrote is printed with its control characters shown as escapes,
so nothing it wrote can drive the terminal.

Exit status: 0 when the app answered (whatever you chose on a card), 1 when it
raised an error instead or kept asking for more details, 2 when it could not
be run at all.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

# The tools beside this one, imported by name because `scripts/` is on the
# path whenever this file runs (`python scripts/try_action.py`).
import try_ai

try:
    import local_env
except ImportError:  # pragma: no cover - only in a repository missing the file
    local_env = None

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent

UsageError = try_ai.UsageError
printable = try_ai.printable
indented = try_ai.indented

#: Where each of the person's details comes from.
PROFILE_ENV = {
    "name": "PIPPA_TRY_NAME",
    "email": "PIPPA_TRY_EMAIL",
    "phone": "PIPPA_TRY_PHONE",
    "location": "PIPPA_TRY_LOCATION",
    "calendar_availability": "PIPPA_TRY_CALENDAR",
}
#: Consent cards one question may show before Pippa stops asking.
MAX_CONSENT_CARDS = 2
#: How long Pippa's egress waits for a service, per try.
EGRESS_TIMEOUT_SECONDS = 15
#: The most of an answer that is read.
MAX_ANSWER_BYTES = 1_000_000
USER_AGENT = "pippa-try-action/1 (a Pippa Agent App, tried by its builder)"
#: How many times a missing detail is asked for before giving up.
TYPING_TRIES = 3
#: The first SDK that knows apps that act for people.
ACTIONS_SDK_VERSION = "0.3.0"

SDK_MISSING = (
    "the Pippa SDK is not installed. It is not in this repository: only the build\n"
    "installs it. Write the question as a test with the fake_actions fixture\n"
    "(docs/ACTION_APPS.md, \"Testing without a network\"), and the build runs it."
)
SDK_TOO_OLD = (
    f"this needs Pippa SDK {ACTIONS_SDK_VERSION} or later, and the one installed here is "
    "{version}:\n"
    "apps that act for people are not open on it yet. Nothing in the app is wrong:\n"
    "ask an organiser."
)

#: The sentences Pippa uses (DESIGN section 14), with <App> and <title> put in.
CONSENT_DENIED = "OK — I didn't share anything with {app}."
CONSENT_EXPIRED = "This request expired. Nothing was shared."
TOO_MANY_ROUNDS = "{app} keeps asking for more details, so I stopped. Nothing was shared."
CANCELLED = "Cancelled. Nothing was sent."
PROPOSAL_EXPIRED = "This request expired. Nothing was sent."
#: What the person types to answer a consent card.
CONSENT_CHOICES = {"a": "always", "always": "always", "j": "once", "just": "once", "once": "once",
                   "d": "deny", "deny": "deny", "n": "deny", "no": "deny"}

_DIGITS = re.compile(r"[0-9]")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$")


# ── Sending for real ─────────────────────────────────────────────────────────


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Pippa never follows a redirect: a 3xx comes back as the answer."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102 - stdlib signature
        return None


def real_send(allowed_hosts, *, opener=None, clock: Callable[[], float] = time.monotonic):
    """A destination handler that sends one request to the real service, as
    Pippa's egress does: https to an allowed host on port 443, no redirects,
    at most 15 seconds and 1 MB. An HTTP error status is an answer. A request
    that could not be sent raises `ConnectionError`; one with no answer in
    time, `TimeoutError` (the platform tells the two apart, as Pippa does)."""
    from pippa_agentapp_sdk.testing import FakeResponse

    allowed = frozenset(host.lower() for host in allowed_hosts)
    opener = opener or urllib.request.build_opener(_NoRedirects())

    def send(request):
        parts = urlsplit(request.url)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or host not in allowed or parts.port not in (None, 443):
            raise ConnectionError(f"try_action.py sends only to {', '.join(sorted(allowed))}")
        data = request.body.encode("utf-8") if request.body is not None else None
        outgoing = urllib.request.Request(request.url, data=data, method=request.method)
        for name, value in request.headers.items():
            outgoing.add_unredirected_header(name, value)
        outgoing.add_unredirected_header("User-Agent", USER_AGENT)
        started = clock()
        try:
            with opener.open(outgoing, timeout=EGRESS_TIMEOUT_SECONDS) as answer:
                status, headers, raw = answer.status, dict(answer.headers.items()), answer.read(MAX_ANSWER_BYTES + 1)
        except urllib.error.HTTPError as answer:
            status = answer.code
            headers = dict(answer.headers.items()) if answer.headers is not None else {}
            raw = answer.read(MAX_ANSWER_BYTES + 1) if answer.fp is not None else b""
        except TimeoutError as exc:          # no answer in time: it may have been received
            raise TimeoutError("the service did not answer in time") from exc
        except urllib.error.URLError as exc:  # DNS, connect, TLS: it never left
            raise ConnectionError(f"could not reach {host}: {type(exc.reason).__name__}") from None
        return FakeResponse(status, headers, raw.decode("utf-8", errors="replace"),
                            delay_seconds=max(0.0, clock() - started))

    return send


class Gate:
    """In front of every destination: only an allowed host, and a request that
    is not a GET only while the person's Confirm is being carried out. What
    it did not send is noted, never what was in it."""

    def __init__(self, handler, allowed_hosts):
        self.handler = handler
        self.allowed = frozenset(allowed_hosts)
        self.confirming = False
        self.notes: list[str] = []
        self.sent: list[tuple[str, str]] = []

    def __call__(self, request):
        host = (urlsplit(request.url).hostname or "").lower()
        if host not in self.allowed:
            self.notes.append(f"{host} was not sent anything: try_action.py sends only to "
                              f"{', '.join(sorted(self.allowed))} (add --allow-host {host} to send there)")
            raise ConnectionError("host not allowed here")
        if request.method != "GET" and not self.confirming:
            self.notes.append(f"a {request.method} to {host} was not sent: only Confirm sends one")
            raise ConnectionError("not a lookup")
        self.sent.append((request.method, host))
        return self.handler(request)


# ── The person's details ─────────────────────────────────────────────────────


def profile_scopes(manifest, sdk) -> list[str]:
    """The details from the person's profile that the manifest declares."""
    return [scope.id for scope in manifest.data_scopes
            if getattr(sdk.SCOPES.get(scope.id), "kind", "") == "profile"]


def read_profile(manifest, sdk, environ) -> dict[str, Any]:
    """The person's details the manifest declares, from `PROFILE_ENV`."""
    profile: dict[str, Any] = {}
    for scope in profile_scopes(manifest, sdk):
        value = (environ.get(PROFILE_ENV[scope]) or "").strip() if scope in PROFILE_ENV else ""
        if not value:
            continue
        if scope == "calendar_availability":
            try:
                value = json.loads(value)
            except ValueError:
                raise UsageError(f'{PROFILE_ENV[scope]} must be a JSON list such as '
                                 '[{"start": "2026-12-24T18:00:00+00:00", "end": "2026-12-24T20:00:00+00:00"}]') from None
            if not isinstance(value, list):
                raise UsageError(f"{PROFILE_ENV[scope]} must be a JSON list")
        profile[scope] = value
    return profile


def detail_problem(scope: str, value: str) -> str | None:
    """Why a typed value is not one Pippa would save, or None (as Pippa
    checks a sharing-profile value)."""
    if not value:
        return "type something, or press Ctrl+C to stop"
    if len(value) > 100:
        return "at most 100 characters"
    if scope == "phone" and not 7 <= len(_DIGITS.findall(value)) <= 20:
        return "a phone number has 7 to 20 digits"
    if scope == "email" and not _EMAIL.match(value):
        return "that is not an email address"
    return None


# ── Talking to the person ────────────────────────────────────────────────────


class Terminal:
    def __init__(self, out, ask, clock):
        self.out = out
        self._ask = ask
        self.clock = clock

    def say(self, text: str = "") -> None:
        print(text, file=self.out, flush=True)

    def ask(self, prompt: str) -> str:
        """One answer. No terminal to answer in is the same as no answer."""
        try:
            return self._ask(prompt).strip()
        except EOFError:
            self.say()
            return ""


def show_consent_card(term: Terminal, platform, consent, manifest, sdk) -> None:
    name = printable(manifest.name)
    say = term.say
    say()
    say("─" * 72)
    say(f"Pippa's consent card:  {name} would like to use your details")
    say(f"  {name} by {printable(manifest.publisher)}")
    for scope_id in consent.scopes:
        scope = manifest.data_scope(scope_id)
        label = sdk.SCOPES[scope_id].label
        value = platform.profile.get(scope_id)
        shown = "(you type it on the card)" if value in (None, "") else printable(
            value if isinstance(value, str) else json.dumps(value))
        if scope_id == "calendar_availability" and value in (None, "", []):
            shown = "(no calendar connected: no busy times)"
        say(f"  {label}: {shown}")
        if scope is not None and scope.why:
            say(f'    {name} says: "{printable(scope.why)}"')
    for scope_id in consent.once_scopes:
        say(f"  {sdk.SCOPES[scope_id].label}: allowed this time")
    hosts = ", ".join(f"{d.host} ({printable(d.purpose)})" for d in manifest.destinations)
    say(f"  Sends to: {hosts}")
    say("  Why and where:")
    say(indented(manifest.privacy_note, "    "))
    say(f"  [a] Always allow for {name}    [j] Just this time    [d] Don't allow")
    minutes = max(0, int((consent.expires_at - platform.now()).total_seconds() // 60))
    say(f"  This request expires in {minutes} minutes.")
    say("─" * 72)


def answer_consent_card(term: Terminal, platform, consent) -> tuple[str, dict[str, str]]:
    """(decision, values typed for missing details)."""
    decision = ""
    while not decision:
        reply = term.ask("Your answer [a/j/d]: ").lower()
        if not reply:
            return "deny", {}
        decision = CONSENT_CHOICES.get(reply, "")
        if not decision:
            term.say("  Type a (Always allow), j (Just this time) or d (Don't allow).")
    values: dict[str, str] = {}
    if decision == "deny":
        return decision, values
    for scope_id in consent.scopes:
        if scope_id == "calendar_availability" or platform.profile.get(scope_id) not in (None, ""):
            continue
        label = platform.manifest.data_scope(scope_id).label if platform.manifest.data_scope(scope_id) else scope_id
        for _ in range(TYPING_TRIES):
            value = term.ask(f"  {label}: ")
            problem = detail_problem(scope_id, value)
            if problem is None:
                values[scope_id] = value
                break
            term.say(f"    {problem}")
        else:
            raise UsageError(f"no {label.lower()} was typed: set {PROFILE_ENV.get(scope_id, scope_id)} "
                             "for the run, or type it on the card")
    return decision, values


def show_confirm_card(term: Terminal, card: dict, proposal, platform) -> None:
    say = term.say
    say()
    say("─" * 72)
    say(f"Pippa's confirmation card:  Confirm: {printable(card['title'])}")
    say(f"  {printable(card['app_name'])} by {printable(card['publisher'])}")
    say(f"  What happens: {printable(card['description'])}")
    destination = card["destination"]
    say(f"  Sends to: {destination['host']} ({printable(destination['purpose'])})")
    once = [field for field in card["fields"] if "shared_just_this_time" in field.get("tags", ())]
    for field in card["fields"]:
        if field in once:
            continue
        tag = "   (from your details)" if "from_your_details" in field.get("tags", ()) else ""
        say(f"  {printable(field['label'])}: {printable(field['value'])}{tag}")
    if once:
        say("  Shared just this time:")
        for field in once:
            say(f"    {printable(field['label'])}: {printable(field['value'])}")
    if card["irreversible"]:
        say("  Can't be undone.")
    else:
        say(f"  You can undo this with {printable(card['app_name'])}.")
    request = card["request"]
    say("  The exact request:")
    say(f"    {request['method']} {printable(request['url'])}")
    for header, value in (request.get("headers") or {}).items():
        say(f"    {printable(header)}: {printable(value)}")
    say(f"    Idempotency-Key: pippa-{proposal.id}")
    if request.get("body"):
        say(indented(request["body"], "    "))
    left = max(0, int((proposal.expires_at - platform.now()).total_seconds()))
    say(f"  [y] Confirm    [n] Cancel    (expires in {left // 60} min {left % 60:02d} s)")
    say("─" * 72)


# ── Running one question ─────────────────────────────────────────────────────


def load_sdk():
    """(the SDK, its `testing` module), or a `UsageError` saying what to install."""
    try:
        import pippa_agentapp_sdk as sdk
    except ImportError:
        raise UsageError(SDK_MISSING) from None
    try:
        from pippa_agentapp_sdk import testing
    except ImportError:
        testing = None
    if testing is None or not hasattr(testing, "FakeActionPlatform") or not hasattr(sdk, "SCOPES"):
        raise UsageError(SDK_TOO_OLD.format(version=getattr(sdk, "__version__", "older")))
    return sdk, testing


def arguments() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python scripts/try_action.py",
        description="Try an app that acts for people against Pippa's real booking sandbox, "
                    "with Pippa's cards in the terminal.",
    )
    parser.add_argument("outcome", help="the outcome to ask, as manifest.yaml names it (tables.book)")
    parser.add_argument("--input", "-i", action="append", default=[], metavar="NAME=VALUE",
                        help="one input of the outcome; repeat for each")
    parser.add_argument("--mode", choices=("none", "remember", "ask"), default="none",
                        help="how the person shares with this app: none (never asked: the consent card "
                             "comes first; the default), remember (Always allow) or ask (every time)")
    parser.add_argument("--allow-host", action="append", default=[], metavar="HOST",
                        help="also send to this declared host, which is not Pippa's sandbox: the details "
                             "really go there when you confirm")
    parser.add_argument("--reply", "-r", action="append", default=[], metavar="REPLY",
                        help="for an app that uses Pippa's AI models: the model's answer to one call")
    parser.add_argument("--replies", metavar="FILE", help="a JSON list of model replies, after any --reply")
    parser.add_argument("--explicit", action="store_true", help="ask it as if the person picked the app with @")
    parser.add_argument("--now", metavar="WHEN", help="the time the question is asked (default: now)")
    return parser


def report_error(term: Terminal, sdk, run) -> None:
    error = run.error
    if isinstance(error, sdk.AgentAppError):
        term.say(f"The app raised {type(error).__name__}.")
        term.say(f"A person would read: {printable(error.user_message)}")
        term.say(f"Its message for the logs: {printable(error)}")
        return
    term.say(f"The app crashed with {type(error).__name__}.")
    term.say(f"A person would read: {try_ai.CRASHED}")
    term.say(printable("".join(traceback.format_exception(error)).rstrip()))


def try_action(args, *, root: Path, term: Terminal, environ, send=None) -> int:
    """Ask the question in `args` of the app in `root`, playing Pippa in the
    terminal. Raises `UsageError` when it cannot be asked."""
    sdk, testing = load_sdk()
    app = try_ai.load_app(root)
    manifest = app.manifest
    if not getattr(manifest, "actions", None):
        raise UsageError("manifest.yaml declares no actions: this is for an app that acts for people "
                         "(docs/ACTION_APPS.md). Try any other app with a test, or scripts/try_ai.py.")
    outcome = manifest.outcome(args.outcome)
    if outcome is None:
        raise UsageError(f"{printable(args.outcome)!r} is not an outcome of this app (its outcomes: "
                         f"{', '.join(manifest.outcome_ids)})")
    inputs = try_ai.parse_inputs(args.input, outcome)
    now = try_ai.parse_now(args.now)
    profile = read_profile(manifest, sdk, environ)

    declared = tuple(manifest.destination_hosts)
    extra = []
    for host in args.allow_host:
        if host.lower() not in declared:
            raise UsageError(f"--allow-host {printable(host)}: manifest.yaml does not declare it "
                             f"(its destinations: {', '.join(declared)})")
        extra.append(host.lower())
    allowed = [host for host in declared if host in sdk.SANDBOX_HOSTS or host in extra]
    gate = Gate(send if send is not None else real_send(allowed, clock=term.clock), allowed)

    app_secrets = {}
    for name in (spec.get("name") for spec in _app_secrets(root)):
        if isinstance(name, str) and environ.get(name):
            app_secrets[name] = environ[name]
    model = None
    if manifest.uses_inference:
        replies = [try_ai.parse_reply(text) for text in args.reply]
        if args.replies:
            replies += try_ai.load_replies(args.replies)
        model = testing.ScriptedModel(replies) if replies else testing.EchoModel()

    platform = testing.FakeActionPlatform(
        manifest, profile=profile, mode=args.mode, destinations={host: gate for host in declared},
        app_secrets=app_secrets, start=now,
    )
    name = printable(manifest.name)
    term.say(f"{name} {printable(manifest.version)}, {outcome.id}, against the real sandbox "
             f"(sharing mode: {args.mode})")
    unset = [PROFILE_ENV[s] for s in profile_scopes(manifest, sdk) if s not in profile and s in PROFILE_ENV]
    if unset:
        term.say(f"Not set, so asked for on the card if the app needs it: {', '.join(unset)}")

    cards = 0
    runs: list[RunSeen] = []
    while True:
        gateway = model_gateway(testing, sdk, manifest, model, now) if model is not None else None
        before = len(platform.lookups)
        run = platform.run(app, outcome.id, inputs, inference=gateway, now=now, explicit=args.explicit,
                           raise_errors=False)
        label = "the first run" if not runs else f"the run after consent card {cards}"
        runs.append(RunSeen(label, platform.lookups[before:], gateway, run.status))
        if run.status != "needs_consent":
            break
        if cards >= MAX_CONSENT_CARDS:
            term.say(TOO_MANY_ROUNDS.format(app=name))
            return 1
        cards += 1
        show_consent_card(term, platform, run.consent, manifest, sdk)
        started = term.clock()
        decision, values = answer_consent_card(term, platform, run.consent)
        platform.advance(term.clock() - started)
        request = platform.decide(decision, values=values)
        if request.decision == "expired":
            term.say(CONSENT_EXPIRED)
            return 0
        if decision == "deny":
            term.say(CONSENT_DENIED.format(app=name))
            return 0

    for note in gate.notes:
        term.say(f"Note: {note}")
    show_runs(term, runs, manifest, sdk)
    term.say()
    if run.status == "failed":
        report_error(term, sdk, run)
        return 1
    result = run.result
    term.say("Answer")
    term.say(indented(result.narrative) if result.narrative else "  (no narrative)")
    term.say()
    term.say("Data")
    term.say(indented(json.dumps(dict(result.data), ensure_ascii=False, default=str)))

    proposal = run.proposal
    if proposal is None:
        term.say()
        term.say("No proposal: there is nothing to confirm.")
        return 0
    show_confirm_card(term, platform.card(proposal), proposal, platform)
    started = term.clock()
    reply = term.ask("Confirm? [y/N]: ").lower()
    platform.advance(term.clock() - started)
    if reply not in ("y", "yes"):
        state = platform.cancel(proposal)
        term.say(PROPOSAL_EXPIRED if state == "expired" else CANCELLED)
        return 0
    seen = len(gate.notes)
    term.say("Pippa fills your details into the stored request now, from what you saved, and forgets "
             "them after sending.")
    gate.confirming = True
    try:
        done = platform.confirm(proposal)
    finally:
        gate.confirming = False
    for note in gate.notes[seen:]:
        term.say(f"Note: {note}")
    if not done.executed:
        term.say(PROPOSAL_EXPIRED if done.state == "expired" else f"Nothing was sent: it is {done.state}.")
        return 0
    tries = "1 try" if done.attempts == 1 else f"{done.attempts} tries"
    status = done.http_status if done.http_status is not None else "no answer"
    term.say(f"Sent once with Idempotency-Key: pippa-{proposal.id} ({tries}; the service answered {status}).")
    term.say(f"Outcome: {done.state}")
    term.say(f"Pippa posts: {printable(done.result_text)}")
    return 0


class RunSeen:
    """One run of the question: which it was, its lookups, its model gateway."""

    def __init__(self, label, lookups, gateway, status):
        self.label = label
        self.lookups = list(lookups)
        self.gateway = gateway
        self.status = status


def model_gateway(testing, sdk, manifest, model, now):
    """A fake gateway for one run of an app that uses Pippa's models, as
    try_ai.py makes it, so its progress lines and model use can be shown."""
    declared = manifest.inference.as_dict() if manifest.inference is not None else {}
    return testing.FakeInference(
        declared, [m for m in manifest.model_ids if m in sdk.APP_CHAT_MODELS], model=model, start=now,
    )


def show_runs(term: Terminal, runs: list, manifest, sdk) -> None:
    """Each run's lookups (labelled by the run they came from), and, for an app
    that uses Pippa's models, its progress lines and model use."""
    several = len(runs) > 1
    for seen in runs:
        ended = " (it ended at a consent card)" if seen.status == "needs_consent" else ""
        if seen.lookups:
            term.say()
            term.say(f"Lookups in {seen.label}{ended}" if several else "Lookups")
            for lookup in seen.lookups:
                term.say(f"  GET {lookup['host']}{printable(lookup['path'])} -> {lookup['outcome']}")
        gateway = seen.gateway
        if gateway is None:
            continue
        if gateway.progress_lines:
            term.say()
            term.say(f"Progress in {seen.label}" if several else "Progress")
            for line in gateway.progress_lines:
                term.say(indented(line))
        limits = gateway.limits
        seconds = (gateway.now() - gateway.started).total_seconds()
        term.say(f"Model use in {seen.label}: " if several else "Model use: ", )
        term.say(f"  {gateway.steps} of {limits.max_steps} model calls, {gateway.tool_calls} of "
                 f"{limits.max_tool_calls} lookups, {gateway.tokens} of {limits.max_total_tokens} tokens, "
                 f"{seconds:g} of {limits.max_seconds} seconds (on the fake's clock)")


def _app_secrets(root: Path) -> list[dict]:
    """The `app_secrets` entries of manifest.yaml, for the app's own keys."""
    try:
        import yaml

        data = yaml.safe_load((root / "manifest.yaml").read_text(encoding="utf-8"))
    except Exception:
        return []
    block = data.get("app_secrets") if isinstance(data, dict) else None
    return [entry for entry in block if isinstance(entry, dict)] if isinstance(block, list) else []


def main(argv: list[str] | None = None, *, root: Path = ROOT, out: Any = None, ask: Callable[[str], str] = input,
         send=None, environ=None, clock: Callable[[], float] = time.monotonic) -> int:
    out = out if out is not None else sys.stdout
    args = arguments().parse_args(argv)
    # The person's details from the environment as it was, before .env: they
    # are never read from a file.
    environ = dict(os.environ if environ is None else environ)
    loaded = local_env.load(root / ".env") if local_env else []
    if loaded:
        print(f"  --  read {', '.join(loaded)} from .env (values not shown)", file=out, flush=True)
        environ.update({name: os.environ[name] for name in loaded if name in os.environ
                        and name not in PROFILE_ENV.values()})
    term = Terminal(out, ask, clock)
    sys.path.insert(0, str(root))
    try:
        return try_action(args, root=root, term=term, environ=environ, send=send)
    except UsageError as exc:
        print(f"Cannot try it: {exc}", file=out, flush=True)
        return 2
    except KeyboardInterrupt:
        print("\nStopped. Nothing more was sent.", file=out, flush=True)
        return 2
    finally:
        sys.path.remove(str(root))
        for name in loaded:
            os.environ.pop(name, None)


if __name__ == "__main__":
    raise SystemExit(main())
