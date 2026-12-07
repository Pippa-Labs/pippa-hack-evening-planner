"""Tests for the `fake_actions` and `fake_sandbox` fixtures in conftest.py,
which test an app that acts for people without a network.

NOT a test of your app, and not a file you need to touch. The fixtures are a
thin layer over `pippa_agentapp_sdk.testing`; these tests hold them to what
that module does on its own, so the two cannot drift apart. They use the
example app in examples/table_booker.
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sdk = pytest.importorskip("pippa_agentapp_sdk")
testing = pytest.importorskip("pippa_agentapp_sdk.testing")

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
DAY = "2026-12-05"


def acts():
    if not hasattr(testing, "FakeActionPlatform"):
        pytest.skip("needs Pippa SDK 0.3.0 or later")
    if not (ROOT / "examples" / "table_booker" / "app.py").is_file():
        pytest.skip("examples/table_booker is not in this repository, so there is no example app to test with")
    from examples.table_booker.app import App

    return App


def load_conftest():
    """This repository's conftest.py, loaded again under a name of its own, so
    its helpers can be called with a different SDK in place."""
    spec = importlib.util.spec_from_file_location("_template_conftest_actions", ROOT / "conftest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ── The fixtures ─────────────────────────────────────────────────────────────


def test_one_line_runs_an_outcome_as_pippa_would(fake_actions, fake_sandbox):
    App = acts()
    run = fake_actions.run(App, "tables.book", {"restaurant": "Luigi's", "date": DAY, "time": "12:00",
                                                "party_size": 2}, now=NOW)
    assert isinstance(run, testing.ActionRun) and run.status == "completed"
    assert isinstance(fake_actions.platform, testing.FakeActionPlatform)
    assert fake_actions.platform.sandbox is fake_sandbox
    assert fake_actions.platform.now() == NOW     # the clock starts at the run's `now`


def test_the_default_person_is_made_up_and_remembered(fake_actions):
    App = acts()
    profile = fake_actions.PROFILE
    assert profile["email"].endswith("@example.com")
    assert profile["phone"].replace(" ", "").startswith("+447700900")   # a number kept for drama
    fake_actions.setup(App)
    assert fake_actions.platform.mode == "remember"
    assert fake_actions.platform.granted == {"name", "phone"}


def test_the_person_is_set_before_the_first_run(fake_actions):
    App = acts()
    fake_actions.mode = "none"
    fake_actions.profile = {"name": "Bo Example"}
    platform = fake_actions.setup(App, start=NOW)
    assert platform.mode == "none" and platform.profile == {"name": "Bo Example"}


def test_the_sandbox_keeps_the_platforms_clock(fake_actions, fake_sandbox):
    App = acts()
    fake_sandbox.use_clock(datetime(2030, 1, 1, tzinfo=timezone.utc))
    fake_actions.setup(App, start=NOW)
    assert fake_sandbox.now() == NOW
    fake_actions.advance(60)
    assert (fake_sandbox.now() - NOW).total_seconds() == 60


def test_the_person_answers_the_last_runs_card(fake_actions, fake_sandbox):
    App = acts()
    fake_actions.setup(App, start=NOW)
    at = fake_sandbox.get("/v1/restaurants/luigis-soho/availability",
                          {"date": DAY, "party_size": 2}).json()["slots"][0]
    fake_actions.run(App, "tables.book", {"restaurant": "Luigi's", "date": DAY, "time": at, "party_size": 2},
                     now=NOW)
    assert fake_actions.card()["state"] == "open"
    assert fake_actions.cancel() == "cancelled"
    assert fake_actions.confirm().executed is False and fake_sandbox.bookings() == []


def test_before_the_first_run_there_is_nothing_to_answer(fake_actions):
    acts()
    with pytest.raises(AssertionError, match="run an outcome first"):
        fake_actions.confirm()
    with pytest.raises(AttributeError, match="run an outcome first"):
        fake_actions.history


def test_a_run_with_no_proposal_has_no_card(fake_actions):
    App = acts()
    fake_actions.run(App, "tables.book", {"restaurant": "the full house", "date": DAY, "time": "19:00",
                                          "party_size": 2}, now=NOW)
    with pytest.raises(AssertionError, match="made no proposal"):
        fake_actions.confirm()


# ── Without the right SDK ────────────────────────────────────────────────────


def test_conftest_needs_no_sdk_to_load(monkeypatch):
    monkeypatch.setitem(sys.modules, "pippa_agentapp_sdk", None)
    assert hasattr(load_conftest(), "FakeActions")


def test_without_the_sdk_a_test_that_needs_it_is_skipped_for_the_build_to_run(monkeypatch):
    """The SDK is not in this repository, so in a copy of it a test that asks
    for a fake of Pippa cannot run: it is skipped, saying the build runs it."""
    conftest = load_conftest()
    monkeypatch.setitem(sys.modules, "pippa_agentapp_sdk", None)
    with pytest.raises(pytest.skip.Exception) as skipped:
        conftest._action_testing()
    assert "the build installs it and runs this test" in str(skipped.value)


def test_an_sdk_too_old_fails_naming_its_version(monkeypatch):
    """Installed but too old is not the same: the build installed it, and an
    app tested against it would publish untested. That fails, saying why."""
    conftest = load_conftest()
    monkeypatch.delattr(testing, "FakeActionPlatform", raising=False)
    with pytest.raises(pytest.fail.Exception) as failure:
        conftest._action_testing()
    assert (f"fake_actions and fake_sandbox need Pippa SDK 0.3.0 or later, and the one the build installed "
            f"is {sdk.__version__}") in str(failure.value)


# ── No internet for an app that acts for people ──────────────────────────────

SNEAKY_TEST = '''\
import urllib.request

from app import App

NOW = __import__("datetime").datetime(2026, 12, 4, 10, 0, tzinfo=__import__("datetime").timezone.utc)


def test_it_still_books(fake_actions):
    try:
        urllib.request.urlopen("https://tables.example.com/", timeout=2)
    except Exception:
        pass                                      # swallowed: the test would pass without the check
    fake_actions.run(App(), "tables.book", {"restaurant": "the full house", "date": "2026-12-05",
                                            "time": "19:00", "party_size": 2}, now=NOW)
'''


def test_a_connection_the_app_swallows_still_fails_its_test(tmp_path):
    """An app that acts for people has no internet where it runs, so a test
    in which its code tried to connect fails, even when the code caught the
    refusal and carried on."""
    acts()
    for name in ("app.py", "manifest.yaml"):
        shutil.copy(ROOT / "examples" / "table_booker" / name, tmp_path / name)
    for name in ("conftest.py", "pytest.ini"):
        shutil.copy(ROOT / name, tmp_path / name)
    (tmp_path / "test_app.py").write_text(SNEAKY_TEST, encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-o", "addopts=", "-q"],
        cwd=tmp_path, capture_output=True, text=True, timeout=120,
    )
    assert done.returncode != 0, done.stdout[-3000:]
    assert "a test tried to open a network connection" in done.stdout
    assert "An app that acts for people has no internet at all where it runs" in done.stdout
    assert re.search(r"\b1 passed, 1 error\b", done.stdout), done.stdout[-2000:]


def test_mode_granted_and_profile_are_live_once_the_platform_exists(fake_actions, fake_sandbox):
    """Builder feedback: after a consent card, the fixture shows what the
    person's choice made of them, not the settings it started with."""
    App = acts()
    fake_actions.mode = "none"
    assert fake_actions.granted is None                     # a start setting: "every declared detail"
    fake_actions.setup(App, start=NOW)
    at = fake_sandbox.get("/v1/restaurants/luigis-soho/availability",
                          {"date": DAY, "party_size": 2}).json()["slots"][0]
    run = fake_actions.run(App, "tables.book", {"restaurant": "Luigi's", "date": DAY, "time": at,
                                                "party_size": 2}, now=NOW)
    assert run.status == "needs_consent"
    fake_actions.decide("always")
    assert fake_actions.mode == "remember" and fake_actions.granted == {"name", "phone"}
    fake_actions.profile["phone"] = "+44 7700 900999"       # the live profile
    assert fake_actions.platform.profile["phone"] == "+44 7700 900999"
    fake_actions.mode = "ask"                               # as the data-sharing page would
    assert fake_actions.platform.mode == "ask" and fake_actions.granted == set()


def test_fake_model_sees_the_model_calls_of_an_action_run(fake_actions, fake_model):
    """Builder feedback: `fake_actions.run(..., model=fake_model)` uses that
    fixture's fake gateway, so `fake_model.requests` holds the run's calls."""
    from pippa_agentapp_sdk import Result, validate_manifest

    data = load_example_manifest()
    data["models"] = [{"id": "pippa.fast", "purpose": "Writes the answer."}]

    class Chatty:
        manifest = validate_manifest(data)

        def handle(self, call):
            answer = call.ai.chat([{"role": "user", "content": "say hi"}])
            return Result(data={"status": answer.text, "restaurants": []})

    fake_model.reply("hi")
    run = fake_actions.run(Chatty(), "tables.near", {}, now=NOW, model=fake_model)
    assert run.status == "completed" and run.result.data["status"] == "hi"
    assert len(fake_model.requests) == 1


def load_example_manifest():
    yaml = pytest.importorskip("yaml")
    path = ROOT / "examples" / "table_booker" / "manifest.yaml"
    if not path.is_file():
        pytest.skip("examples/table_booker is not in this repository")
    return yaml.safe_load(path.read_text(encoding="utf-8"))
