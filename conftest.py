"""No test may touch the network. This makes that true rather than advised.

(It also skips the app's tests while `app_author_name` in manifest.yaml is
still empty: see `_no_author_name_yet` below. It gives an app that uses
Pippa's AI models a fake model to test with: `fake_model`. And it gives an app
that acts for people a fake of Pippa and of its booking sandbox:
`fake_actions` and `fake_sandbox`, at the end.)

The template tells you four times to keep the network out of your tests, and
until now nothing enforced it. A test that really calls the API passes on your
machine, passes in the build, and then fails on a train, in a hotel, or on the
morning the service has an outage — and the failure arrives looking like a bug
in your app rather than a bug in your test.

It is also slow, and it makes your expected numbers change overnight.

So every outbound socket is refused while the suite runs. If a test reaches
for the network it fails immediately, with a message naming the host it tried
to reach and what to do instead.

**You do not need to change anything to benefit from this.** It is on by
default for every test in the repository.

**An app that uses Pippa's AI models gets one more check.** Its tools run
inside the model loop, and a `@tool` turns any exception into an error the
model reads, so a refused connection there would not fail the test: the
scripted model answers anyway, and the test passes without the tools' code
ever having run. So in a repository whose manifest declares `models:`, and in
any test that uses the `fake_model` fixture, a refused connection that the code
caught fails the test when it ends, with the same message. Every other app's
tests behave exactly as they always have.

If you genuinely want one test to call the real API — to check your parsing
against reality once, by hand — mark it:

    @pytest.mark.network
    def test_the_real_api_still_returns_what_i_expect():
        ...

It is deselected by default (see `pytest.ini`), so it cannot creep into the
build, and nothing in the push loop runs it.

**Keys.** A test marked `network` also gets the values in `.env` (only the
names not already set), so it can call an API that needs the app's key. No
other test does: they run exactly as they run in the build, where there is no
`.env`. A test of what your app does when a key is missing sets it up itself,
with `monkeypatch.delenv("NAME", raising=False)`.
"""

from __future__ import annotations

import functools
import importlib.util
import os
import socket
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
#: Folders whose tests need no author name in manifest.yaml: the template's
#: own tools, and the examples, which have manifests of their own.
OWN_MANIFESTS = (ROOT / "scripts", ROOT / "examples")


def _dot_env() -> dict:
    """The values in `.env`, read by `scripts/local_env.py`, or none."""
    path = ROOT / "scripts" / "local_env.py"
    if not path.is_file():
        return {}
    spec = importlib.util.spec_from_file_location("_pippa_local_env", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    values: dict = {}
    module.load(ROOT / ".env", environ=values)
    return values


def _no_author_name_yet() -> bool:
    """True while manifest.yaml names nobody, as the template ships it.

    `app_author_name: ""` is the template's placeholder, and until it is
    filled in (Claude asks for it first, CLAUDE.md step 1) the Pippa SDK
    refuses the manifest, so `App()` cannot be built and every test of the app
    would fail with the same sentence. The build publishes nothing in that
    state ("Nothing to publish yet") and runs no tests, so the tests are
    skipped here too, with the reason, rather than failing for something that
    is not a bug.

    An older manifest with `publisher:` under `app:` instead still names
    somebody, so its tests run.
    """
    try:
        import yaml

        data = yaml.safe_load((ROOT / "manifest.yaml").read_text(encoding="utf-8"))
    except Exception:
        return False
    if not isinstance(data, dict) or "app_author_name" not in data:
        return False
    named = data.get("app_author_name")
    publisher = data.get("app", {}).get("publisher") if isinstance(data.get("app"), dict) else None
    return all(value is None or (isinstance(value, str) and not value.strip())
               for value in (named, publisher))


def pytest_collection_modifyitems(config, items):
    """Skip the app's tests while manifest.yaml has no author name yet.

    Only the app's: the tests in `scripts/` cover the template's own tools,
    which need no author name, and the ones in `examples/` test apps with
    manifests of their own.
    """
    if not _no_author_name_yet():
        return
    skip = pytest.mark.skip(
        reason="manifest.yaml has no app_author_name yet, so the Pippa SDK refuses "
               "it. Fill it in first (CLAUDE.md, step 1).",
    )
    for item in items:
        parents = Path(item.path).resolve().parents
        if not any(folder in parents for folder in OWN_MANIFESTS):
            item.add_marker(skip)


@functools.lru_cache(maxsize=None)
def _declares_models() -> bool:
    """True when manifest.yaml declares `models:`: an app that uses Pippa's AI
    models, whose tools a model loop runs (see `_no_network`)."""
    try:
        import yaml

        data = yaml.safe_load((ROOT / "manifest.yaml").read_text(encoding="utf-8"))
    except Exception:
        return False
    return isinstance(data, dict) and bool(data.get("models"))


@functools.lru_cache(maxsize=None)
def _acts_for_people() -> bool:
    """True when manifest.yaml declares `actions:`: an app that acts for
    people, which has no internet of its own at all (see `_no_network`)."""
    try:
        import yaml

        data = yaml.safe_load((ROOT / "manifest.yaml").read_text(encoding="utf-8"))
    except Exception:
        return False
    return isinstance(data, dict) and bool(data.get("actions"))


#: Whether a test's own body failed, for `_no_network` to read when it ends.
_CALL_FAILED = pytest.StashKey[bool]()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if call.when == "call":
        item.stash[_CALL_FAILED] = report.failed
    return report


class NetworkUsedInATest(RuntimeError):
    """A test tried to open a socket."""


_real_socket = socket.socket
_real_create_connection = socket.create_connection

#: Said when a refused connection was caught by the code under test, so the
#: test carried on as if nothing had happened (see `_no_network`).
_CAUGHT = (
    "\n"
    "\n"
    "The code caught that error and carried on: a @tool turns every exception\n"
    "into an error the model reads, and so does `except Exception`. So the\n"
    "test went on without the data its tools were meant to fetch."
)
#: Added for an app that acts for people (manifest.yaml declares `actions:`,
#: or the test uses `fake_actions`), whose code has no internet where it runs.
_ACTS = (
    "\n"
    "\n"
    "An app that acts for people has no internet at all where it runs: every\n"
    "request goes through call.http.get or call.actions.propose, and in a test\n"
    "the `fake_actions` fixture answers them (docs/ACTION_APPS.md)."
)


def _refusal(where: str, address=None) -> str:
    """The sentence for a refused connection: where it was going, and what to
    do instead."""
    target = ""
    if isinstance(address, (tuple, list)) and address:
        target = f" to {address[0]}"
    return (
        f"a test tried to open a network connection{target} (via {where}).\n"
        "\n"
        "Tests must not call the real API: the suite would then fail offline, "
        "and its expected values would change whenever the data does.\n"
        "\n"
        "Replace the one method that does the HTTP, on the instance:\n"
        "\n"
        "    app = App()\n"
        "    app._fetch = lambda url, timeout=6.0: SAMPLE_RESPONSE\n"
        "\n"
        "A test of an app that uses Pippa's AI models never reaches a model\n"
        "either: run it with the `fake_model` fixture (docs/AI_APPS.md)."
    )


@pytest.fixture(autouse=True)
def _no_network(request, monkeypatch):
    """Refuse every outbound connection for the duration of each test.

    A test marked `network` is let through, with the keys from `.env`.

    A refusal raises at once, so a test that fetches directly fails there.
    For an app that uses Pippa's AI models (manifest.yaml declares `models:`,
    or the test uses `fake_model`), and for an app that acts for people
    (`actions:`, or the test uses `fake_actions`), every refusal is also
    counted, and one that the code caught fails the test when it ends: a
    `@tool`, a bare `except:` or another thread would otherwise hide it. A
    test that has already failed is not failed twice.
    """
    if request.node.get_closest_marker("network"):
        for name, value in _dot_env().items():
            if name not in os.environ:
                monkeypatch.setenv(name, value)
        yield
        return

    refused: list[str] = []
    acts = "fake_actions" in request.fixturenames or _acts_for_people()

    def refuse(where: str, address=None):
        message = _refusal(where, address) + (_ACTS if acts else "")
        refused.append(message)
        raise NetworkUsedInATest(message)

    class _Blocked(_real_socket):
        def connect(self, address):          # noqa: D102 - stdlib signature
            refuse("socket.connect", address)

        def connect_ex(self, address):       # noqa: D102
            refuse("socket.connect_ex", address)

    def _blocked_create_connection(address, *args, **kwargs):
        refuse("socket.create_connection", address)

    socket.socket = _Blocked
    socket.create_connection = _blocked_create_connection
    try:
        yield
    finally:
        socket.socket = _real_socket
        socket.create_connection = _real_create_connection
    if refused and not request.node.stash.get(_CALL_FAILED, False) and (
            "fake_model" in request.fixturenames or _declares_models() or acts):
        pytest.fail(refused[0] + _CAUGHT, pytrace=False)


# ── A fake of Pippa's AI models ──────────────────────────────────────────────
#
# For an app that declares `models:` in manifest.yaml (docs/AI_APPS.md). A test
# never reaches a real model: the sockets above are closed, and a real model
# would answer differently every time and spend somebody's AI allowance. So the
# model is scripted, and the SDK's own fake of Pippa's AI gateway stands in front
# of it, applying the question's limits the way Pippa does.
#
# Built on `pippa_agentapp_sdk.testing` and nothing else, so it cannot drift from
# what the SDK does in production. The SDK is not in this repository: the build
# installs it before the tests run. So it is imported only when a test asks for
# the fixture, never when this file loads, and a test that asks for it where
# the SDK is not installed is skipped rather than failed.


class FakeModel:
    """Pippa's AI models, faked for one test: what the `fake_model` fixture gives.

        def test_it_answers(fake_model):
            app = App()
            app._fetch = lambda url, timeout=6.0: SAMPLE_RESPONSE   # no network here
            fake_model.reply(
                {"tool": "find_place", "arguments": {"name": "Keswick"}},
                "Saturday morning is driest in Keswick.",
            )
            completed = fake_model.run(app, "walk.weather",
                                       {"question": "a walk in Keswick on Saturday"}, now=NOW)
            assert "Saturday" in completed.result.narrative

    `reply(...)` scripts the model, one reply per model call. With no script,
    every call is answered with the last thing the app said to the model.
    `run(...)` runs one outcome through the same runner Pippa uses and returns
    the `CompletedCall`. Afterwards `requests` are the requests the app sent the
    model, `progress` the progress lines it reported, and `inference` the fake
    gateway itself (`steps`, `tool_calls`, `tokens`).
    """

    def __init__(self, testing, chat_models):
        self._testing = testing
        self._chat_models = tuple(chat_models)
        #: What answers the model calls: the `ScriptedModel` of `reply()`, a
        #: dict of them by model id (`reply(..., model=...)`), or None for the
        #: SDK's `EchoModel`.
        self.model = None
        #: The fake gateway of the last `run()`, a `testing.FakeInference`.
        self.inference = None

    def reply(self, *replies, model=None):
        """Script the model's answers, one per model call, in order. A reply is
        text, a tool call (`{"tool": "find_place", "arguments": {...}}`), a list
        of tool calls, both (`{"text": ..., "tool_calls": [...]}`), or a refusal
        Pippa would give (`{"error": "budget_exhausted", "scope": "user"}`).
        Returns the `ScriptedModel`.

        A call the SDK makes for the app uses a reply too. A busy or unavailable
        refusal (`{"error": "model_unavailable"}`, `"rate_limited"`) is asked
        again once, and an unavailable model is then replaced by the app's next
        declared model, which is asked twice in the same way. So one such
        refusal alone runs out of replies: script every attempt.

        `model="pippa.fast"` scripts that one model only, for an app that
        declares more than one: call `reply` once for each model the test
        needs, to test a fallback. A call to a model with no script of its own
        fails the test, naming the model. Without `model=`, one script answers
        every model, and replaces any per-model ones.
        """
        script = self._testing.ScriptedModel(replies)
        if model is None:
            self.model = script
            return script
        if not isinstance(model, str) or not model:
            raise TypeError('model= is a model id, such as "pippa.fast"')
        scripts = self.model if isinstance(self.model, dict) else {}
        scripts[model] = script
        self.model = scripts
        return script

    def run(self, app, outcome_id, inputs=None, *, limits=None, seconds_per_call=None,
            **options):
        """Run one outcome of `app` (an `App`, or the class) the way Pippa does,
        with this fake model, and return the `CompletedCall`.

        The question gets the models and the limits the manifest declares, as it
        would in Pippa; `limits={"max_steps": 2}` changes some of them for this
        run. Each model call takes one second of the question's time on the
        fake's own clock, and the app's own requests and sleeps take none;
        `seconds_per_call=20` makes it twenty, to see the app stop at
        `max_seconds` without waiting.
        `options` go to `run_outcome`: `now=`, `explicit=`, `granted_secrets=`,
        `request_id=`, `deadline=`, and `model=` (a function of the request that
        answers every call, instead of a script).
        """
        app = app() if isinstance(app, type) else app
        self.gateway_for(app, limits=limits, seconds_per_call=seconds_per_call, now=options.get("now"))
        return self._testing.run_outcome(
            app, outcome_id, inputs, inference=self.inference, **options
        )

    def gateway_for(self, app, *, limits=None, seconds_per_call=None, now=None):
        """A new fake gateway for one run of `app`, answered by this fake's
        model, kept as `inference` so `requests` and `progress` read it. `run`
        uses it, and so does `fake_actions.run(App(), ..., model=fake_model)`
        for an app that acts for people and uses Pippa's models."""
        manifest = app.manifest
        declared = manifest.inference.as_dict() if manifest.inference is not None else {}
        clock = {} if seconds_per_call is None else {"seconds_per_call": seconds_per_call}
        # The same models and limits `run_outcome` chooses when it makes the fake
        # gateway itself; made here so that this test can look at it afterwards.
        self.inference = self._testing.FakeInference(
            {**declared, **dict(limits or {})},
            [model for model in manifest.model_ids if model in self._chat_models],
            model=self.model,
            start=now,
            **clock,
        )
        return self.inference

    @property
    def requests(self) -> list:
        """The requests the app sent the model in the last run, as it sent them:
        `fake_model.run(...)`'s, or `fake_actions.run(..., model=fake_model)`'s
        (an app that acts for people and uses Pippa's models). A run given
        `model=fake_model.reply(...)` (the script, not the fixture) keeps its own
        fake gateway: read `fake_actions.platform.runs` and the app's result."""
        return list(self.inference.requests) if self.inference is not None else []

    @property
    def progress(self) -> list:
        """The progress lines the app reported in the last run, as Pippa got them."""
        return list(self.inference.progress_lines) if self.inference is not None else []

    def __repr__(self) -> str:
        return f"FakeModel(model={self.model!r}, inference={self.inference!r})"


def _ai_testing():
    """(`pippa_agentapp_sdk.testing`, `APP_CHAT_MODELS`). Without the SDK, as in
    a copy of this repository, the test is skipped: the build runs it. An SDK
    that is installed but too old fails the test, saying so."""
    try:
        import pippa_agentapp_sdk as sdk
    except ImportError:
        pytest.skip("the Pippa SDK is not in this repository: the build installs it "
                    "and runs this test")
    try:
        from pippa_agentapp_sdk import testing

        return testing, sdk.APP_CHAT_MODELS
    except (ImportError, AttributeError):
        pytest.fail(
            f"fake_model needs Pippa SDK 0.2.0 or later, and the one the build installed is "
            f"{getattr(sdk, '__version__', 'older')}: Pippa's AI models are not open to apps "
            "on it yet. Nothing in the app is wrong: ask an organiser.",
            pytrace=False,
        )


@pytest.fixture
def fake_model():
    """A fake of Pippa's AI models for one test (`FakeModel`, above).

    For an app that declares `models:`. docs/AI_APPS.md, "Testing with a fake
    model", has the examples.
    """
    testing, chat_models = _ai_testing()
    return FakeModel(testing, chat_models)


# ── A fake of Pippa, for an app that acts for people ─────────────────────────
#
# For an app that declares `data_scopes`, `destinations`, `actions` and
# `privacy_note` (docs/ACTION_APPS.md). A test never reaches a real service:
# the sockets above are closed. The SDK's fake of Pippa stands in for the
# platform (consent, the person's details, the egress rules, the confirmation
# card), and its copy of Pippa's booking sandbox answers the requests, in the
# test's own process.
#
# Built on `pippa_agentapp_sdk.testing` and nothing else, so it cannot drift
# from what the SDK does in production. The SDK is not in this repository: the
# build installs it before the tests run. So it is imported only when a test
# asks for a fixture, never when this file loads, and a test that asks for one
# where the SDK is not installed is skipped rather than failed.


class FakeActions:
    """Pippa, faked for one test of an app that acts for people: what the
    `fake_actions` fixture gives.

        def test_it_proposes_the_booking(fake_actions):
            run = fake_actions.run(App(), "tables.book", INPUTS, now=NOW)
            assert run.proposal is not None        # a confirmation card; nothing sent
            done = fake_actions.confirm()          # the person presses Confirm
            assert done.state == "succeeded"

    `run(app, outcome_id, inputs, now=...)` runs one outcome the way Pippa
    runs an app that acts for people and returns how the run ended (the SDK's
    `ActionRun`: `status` is `completed`, `needs_consent` or `failed`;
    `proposal`, `consent`, `result`). The first run makes the platform, with
    its clock starting at `now` (or `start`, if set).

    Before the first run, set what the person is like: `profile` (made-up
    details, by scope id: `PROFILE` until you change it), `mode` (`remember`,
    the default, as if they had pressed "Always allow"; `none`, never asked
    yet, so the first use shows the consent card; or `ask`), `granted` (which
    details are remembered; default every one the manifest declares),
    `destinations` (a handler for any host other than the sandbox) and
    `app_secrets` (the app's own keys, by name). `setup(app)` makes the
    platform now, for a test that asks the sandbox something first.

    `profile`, `mode` and `granted` are LIVE once the first run made the
    platform: after `decide("always")` they read what the person's choice
    made of them (`mode == "remember"`, `granted` the remembered details),
    and setting one then changes the platform's, as the person's data-sharing
    page would. Before that they are the settings the platform starts with
    (`granted` None means "every declared detail" in mode `remember`).

    For an app that also uses Pippa's models, pass the `fake_model` fixture
    as the model, `run(App(), ..., model=fake_model)`, after
    `fake_model.reply(...)`: then `fake_model.requests` and
    `fake_model.progress` hold that run's model calls and progress lines.

    Then play the person: `confirm()`, `cancel()`, `card()` (the last run's
    proposal unless you name one), `decide("always" | "once" | "deny",
    values=...)` on a consent card, `advance(seconds)`. Everything else is
    the SDK's `FakeActionPlatform`, as `platform`: `history`, `audit`,
    `blocked`, `lookups`, `proposals`, `consent_request`, `set_mode`,
    `revoke` and the rest.
    """

    #: A made-up person. Never put a real person's details in a test.
    PROFILE = {
        "name": "Ada Example",
        "email": "ada@example.com",
        "phone": "+44 7700 900123",
        "location": "Soho, London",
    }

    def __init__(self, testing, sandbox):
        self._testing = testing
        #: The copy of Pippa's booking sandbox the requests reach (`fake_sandbox`).
        self.sandbox = sandbox
        #: The SDK's `FakeActionPlatform`, once the first run (or `setup`) made it.
        self.platform = None
        self._profile = dict(self.PROFILE)
        self._mode = "remember"
        self._granted = None
        self.destinations = {}
        self.app_secrets = {}
        self.start = None
        #: How the last run ended.
        self.last = None

    # The person: start settings until the platform exists, its live state after.

    @property
    def profile(self):
        return self.platform.profile if self.platform is not None else self._profile

    @profile.setter
    def profile(self, value):
        if self.platform is not None:
            self.platform.profile = dict(value)
        self._profile = dict(value)

    @property
    def mode(self):
        return self.platform.mode if self.platform is not None else self._mode

    @mode.setter
    def mode(self, value):
        if self.platform is not None:
            if value == "none":         # as if never asked: nothing remembered
                self.platform.mode, self.platform.granted = "none", set()
            else:
                self.platform.set_mode(value)
        self._mode = value

    @property
    def granted(self):
        return self.platform.granted if self.platform is not None else self._granted

    @granted.setter
    def granted(self, value):
        if self.platform is not None:
            self.platform.set_mode("remember", value)
        self._granted = None if value is None else set(value)

    def setup(self, app, **options):
        """Make the platform for `app` (an `App`, or the class) now, from the
        settings above; `options` replace any of them (`start=NOW`, ...).
        Returns the platform."""
        app = app() if isinstance(app, type) else app
        settings = {
            "profile": self._profile, "mode": self._mode, "granted": self._granted,
            "sandbox": self.sandbox, "destinations": self.destinations,
            "app_secrets": self.app_secrets, "start": self.start,
        }
        settings.update(options)
        self.platform = self._testing.FakeActionPlatform(app.manifest, **settings)
        # The sandbox keeps the platform's time from now on, whatever it used
        # before: a booking is "in the past" or not by the same clock.
        self.sandbox.use_clock(self.platform.now)
        return self.platform

    def run(self, app, outcome_id, inputs=None, **options):
        """Run one outcome of `app` as Pippa would, and return how it ended.
        `options` go to the platform's `run`: `now=`, `explicit=`, `model=`
        (for an app that also uses Pippa's AI models: the `fake_model` fixture,
        or a script), `raise_errors=`."""
        app = app() if isinstance(app, type) else app
        if self.platform is None:
            self.setup(app, start=self.start if self.start is not None else options.get("now"))
        model = options.get("model")
        if isinstance(model, FakeModel):
            # The fixture: its fake gateway answers, so its `requests` see this run.
            options.pop("model")
            options["inference"] = model.gateway_for(app, now=options.get("now") or self.platform.now())
        self.last = self.platform.run(app, outcome_id, inputs, **options)
        return self.last

    def _proposal(self, proposal):
        if proposal is not None:
            return proposal
        if self.last is None or self.last.proposal is None:
            raise AssertionError("the last run made no proposal, so there is no card to answer")
        return self.last.proposal

    def confirm(self, proposal=None):
        """The person presses Confirm: the stored request is sent, once. The
        SDK's `ConfirmResult` (`state`, `http_status`, `result_text`, ...)."""
        return self._platform().confirm(self._proposal(proposal))

    def cancel(self, proposal=None):
        """The person presses Cancel: nothing is sent. The proposal's state."""
        return self._platform().cancel(self._proposal(proposal))

    def card(self, proposal=None):
        """The confirmation card's data, as Pippa builds it."""
        return self._platform().card(self._proposal(proposal))

    def _platform(self):
        if self.platform is None:
            raise AssertionError("run an outcome first: fake_actions.run(App(), outcome_id, inputs)")
        return self.platform

    def __getattr__(self, name):
        platform = self.__dict__.get("platform")
        if platform is None or name.startswith("_"):
            raise AttributeError(f"{name}: run an outcome first (fake_actions.run(App(), ...))")
        return getattr(platform, name)

    def __repr__(self) -> str:
        return f"FakeActions(mode={self.mode!r}, platform={self.platform!r})"


#: The first SDK with fakes for apps that act for people.
ACTIONS_SDK_VERSION = "0.3.0"


def _action_testing():
    """`pippa_agentapp_sdk.testing`. Without the SDK, as in a copy of this
    repository, the test is skipped: the build runs it. An SDK that is
    installed but too old fails the test, saying so."""
    try:
        import pippa_agentapp_sdk as sdk
    except ImportError:
        pytest.skip("the Pippa SDK is not in this repository: the build installs it "
                    "and runs this test")
    try:
        from pippa_agentapp_sdk import testing

        if not (hasattr(testing, "FakeActionPlatform") and hasattr(testing, "FakeBookingSandbox")):
            raise AttributeError("FakeActionPlatform")
        return testing
    except (ImportError, AttributeError):
        pytest.fail(
            f"fake_actions and fake_sandbox need Pippa SDK {ACTIONS_SDK_VERSION} or later, and "
            f"the one the build installed is {getattr(sdk, '__version__', 'older')}: apps that act "
            "for people are not open on it yet. Nothing in the app is wrong: ask an organiser.",
            pytrace=False,
        )


@pytest.fixture
def fake_sandbox():
    """Pippa's booking sandbox (sandbox.getpippa.ai), in this process: the
    SDK's `FakeBookingSandbox`, empty at the start of each test.
    `bookings()` and `appointments()` list what is booked."""
    return _action_testing().FakeBookingSandbox()


@pytest.fixture
def fake_actions(fake_sandbox):
    """A fake of Pippa for one test of an app that acts for people
    (`FakeActions`, above), sending to `fake_sandbox`. docs/ACTION_APPS.md,
    "Testing without a network", has the examples."""
    return FakeActions(_action_testing(), fake_sandbox)
