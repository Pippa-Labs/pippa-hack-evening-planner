"""Tests for scripts/routing_check.py: what it tells you to try once the app
is live, for an app that acts for people and for every other app.

NOT a test of your app, and not a file you need to touch. Each test writes a
manifest into a folder of its own and runs the check on it.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import routing_check  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
#: The line every app without actions has always been given, word for word.
CHANGE_LINE = " explain it, a request to CHANGE something rather than be told)"


@pytest.fixture
def check(tmp_path, monkeypatch, capsys):
    """Run routing_check.main() on `manifest` (a mapping): (status, printed)."""
    yaml = pytest.importorskip("yaml")
    pytest.importorskip("pippa_agentapp_sdk")
    monkeypatch.setattr(routing_check, "ROOT", tmp_path)
    monkeypatch.setattr(routing_check, "errors", [])
    monkeypatch.setattr(routing_check, "warnings", [])
    for name in ("GREEN", "RED", "YELLOW", "DIM", "PLAIN"):
        monkeypatch.setattr(routing_check, name, "")

    def run(manifest: dict):
        (tmp_path / "manifest.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
        status = routing_check.main()
        return status, capsys.readouterr().out

    return run


def plain_manifest() -> dict:
    """An app that acts for nobody: it answers, and changes nothing. Its own,
    so the test does not depend on the app this repository holds."""
    return {
        "manifest_version": 1,
        "persistence": "none",
        "app_author_name": "Tidewatcher",
        "app": {"id": "hack.tide_times", "name": "Tide Times", "version": "0.1.0",
                "summary": "Says when the next high tide is at a port you name, and how high it is."},
        "agent_types": ["personal"],
        "outcomes": [{
            "id": "tide.times",
            "summary": "Say when the next high tide is at a named port",
            "example_phrases": ["when is high tide at", "tide times for", "next high tide at",
                                "how high is the tide at"],
            "inputs": [],
            "output": [{"name": "next_high", "type": "string"}],
        }],
    }


def example_manifest() -> dict:
    import yaml

    if not (ROOT / "examples" / "table_booker" / "manifest.yaml").is_file():
        pytest.skip("examples/table_booker is not in this repository, so there is no example app to test with")
    return yaml.safe_load((ROOT / "examples" / "table_booker" / "manifest.yaml").read_text(encoding="utf-8"))


def test_an_app_without_actions_is_still_told_a_change_should_not_reach_it(check):
    status, printed = check(plain_manifest())
    assert CHANGE_LINE in printed
    assert "confirmation card" not in printed


def test_an_app_that_acts_is_not_told_that_a_change_never_reaches_it(check):
    sdk = pytest.importorskip("pippa_agentapp_sdk")
    if not hasattr(sdk, "SCOPES"):
        pytest.skip("needs Pippa SDK 0.3.0 or later")
    status, printed = check(example_manifest())
    assert "CHANGE something" not in printed
    assert "Should reach your app and show Pippa's confirmation card" in printed
    assert "    - Book a table ..." in printed and "    - Cancel a booking ..." in printed
    assert " explain it, a request to do something your manifest does not declare)" in printed
    assert 'and a typed "yes" never confirms.)' in printed


def test_the_example_app_passes_the_routing_check(check):
    sdk = pytest.importorskip("pippa_agentapp_sdk")
    if not hasattr(sdk, "SCOPES"):
        pytest.skip("needs Pippa SDK 0.3.0 or later")
    status, printed = check(example_manifest())
    assert status == 0, printed
    assert " FAIL" not in printed


def test_the_docstring_says_where_an_app_that_acts_is_reached():
    text = routing_check.__doc__
    assert "a request to DO" in text and "own Pippa chat" in text
