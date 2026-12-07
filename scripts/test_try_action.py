"""Tests for scripts/try_action.py, which tries an app that acts for people
against Pippa's real booking sandbox, with Pippa's cards in the terminal.

NOT a test of your app, and not a file you need to touch. It covers the tool
that ships with the template, which is why it lives next to it. None of them
reaches the network: the real sandbox is replaced by the SDK's copy of it
(`send=`), and the real sender is given a stand-in for urllib's opener. The
person's answers are scripted (`ask=`), and so is the clock where it matters.
"""

from __future__ import annotations

import io
import shutil
import sys
import urllib.error
from datetime import datetime, timezone
from email.message import Message
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import try_action  # noqa: E402

sdk = pytest.importorskip("pippa_agentapp_sdk")
testing = pytest.importorskip("pippa_agentapp_sdk.testing")
if not hasattr(testing, "FakeActionPlatform"):
    pytest.skip("try_action.py needs Pippa SDK 0.3.0 or later", allow_module_level=True)

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "table_booker"
NOW = "2026-12-04T10:00:00+00:00"
DAY = "2026-12-05"
#: A made-up person, as a builder would set them for one run.
PERSON = {"PIPPA_TRY_NAME": "Ada Example", "PIPPA_TRY_PHONE": "+44 7700 900123"}


class Recorder:
    """The sandbox, in this process, noting each request it was sent."""

    def __init__(self):
        self.sandbox = testing.FakeBookingSandbox(clock=datetime.fromisoformat(NOW))
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        return self.sandbox(request)


@pytest.fixture
def booker(tmp_path):
    """A repository whose app is the example table booker."""
    if not EXAMPLE.is_dir():
        pytest.skip("examples/table_booker is not in this repository, so there is no example app to test with")
    for name in ("app.py", "manifest.yaml"):
        shutil.copy(EXAMPLE / name, tmp_path / name)
    return tmp_path


def free_time(recorder) -> str:
    answer = recorder.sandbox.get("/v1/restaurants/luigis-soho/availability", {"date": DAY, "party_size": 2})
    return answer.json()["slots"][0]


def run(root, argv, answers=(), *, send=None, environ=None, clock=None):
    """(exit status, everything printed)."""
    out = io.StringIO()
    replies = list(answers)

    def ask(prompt):
        out.write(prompt)
        if not replies:
            raise EOFError
        return replies.pop(0)

    status = try_action.main(
        ["--now", NOW, *argv], root=root, out=out, ask=ask, send=send,
        environ=dict(PERSON if environ is None else environ), clock=clock or (lambda: 0.0),
    )
    return status, out.getvalue()


def book(at):
    return ["tables.book", "--input", "restaurant=Luigi's", "--input", f"date={DAY}",
            "--input", f"time={at}", "--input", "party_size=2"]


# ── The whole flow ───────────────────────────────────────────────────────────


def test_first_use_asks_then_shows_the_card_and_books_only_on_yes(booker):
    recorder = Recorder()
    at = free_time(recorder)
    status, printed = run(booker, book(at), ["a", "y"], send=recorder)
    assert status == 0, printed
    assert "Pippa's consent card:  Table Booker would like to use your details" in printed
    assert "  Your phone number: +44 7700 900123" in printed
    assert '    Table Booker says: "The restaurant calls this number if your booking changes' in printed
    assert "[a] Always allow for Table Booker    [j] Just this time    [d] Don't allow" in printed
    assert "Pippa's confirmation card:  Confirm: Book a table" in printed
    assert "  Can't be undone." in printed
    assert f"  Your phone number: +44 7700 900123   (from your details)" in printed
    assert "Pippa posts: Done: Book a table - LUI-" in printed
    assert printed.rstrip().endswith(f"(Luigi's, {DAY}, {at})")
    [booking] = recorder.sandbox.bookings()
    assert booking["time"] == at
    posts = [r for r in recorder.requests if r.method != "GET"]
    assert len(posts) == 1
    key = posts[0].headers["idempotency-key"]
    assert key.startswith("pippa-prp_") and f"Sent once with Idempotency-Key: {key} (1 try; the service answered 201)" in printed


def test_every_lookup_is_a_get_to_the_sandbox_and_is_listed(booker):
    recorder = Recorder()
    status, printed = run(booker, book(free_time(recorder)), ["a", "n"], send=recorder)
    assert status == 0
    assert {(r.method, r.url.split("/")[2]) for r in recorder.requests} == {("GET", "sandbox.getpippa.ai")}
    assert "  GET sandbox.getpippa.ai/v1/restaurants -> 200" in printed
    assert "  GET sandbox.getpippa.ai/v1/restaurants/luigis-soho/availability -> 200" in printed


def test_no_on_the_card_sends_nothing(booker):
    recorder = Recorder()
    status, printed = run(booker, book(free_time(recorder)), ["a", "n"], send=recorder)
    assert status == 0
    assert printed.rstrip().endswith("Cancelled. Nothing was sent.")
    assert recorder.sandbox.bookings() == []


def test_dont_allow_shares_nothing(booker):
    recorder = Recorder()
    status, printed = run(booker, book(free_time(recorder)), ["d"], send=recorder)
    assert status == 0
    assert printed.rstrip().endswith("OK — I didn't share anything with Table Booker.")
    assert "confirmation card" not in printed and recorder.sandbox.bookings() == []


def test_a_remembered_person_gets_no_consent_card(booker):
    recorder = Recorder()
    status, printed = run(booker, ["--mode", "remember", *book(free_time(recorder))], ["y"], send=recorder)
    assert status == 0
    assert "consent card" not in printed and len(recorder.sandbox.bookings()) == 1


def test_a_missing_detail_is_typed_on_the_card_and_checked(booker):
    recorder = Recorder()
    status, printed = run(booker, book(free_time(recorder)), ["j", "123", "+44 7700 900123", "y"],
                          send=recorder, environ={"PIPPA_TRY_NAME": "Ada Example"})
    assert status == 0, printed
    assert "  Your phone number: (you type it on the card)" in printed
    assert "a phone number has 7 to 20 digits" in printed
    assert len(recorder.sandbox.bookings()) == 1
    assert "Not set, so asked for on the card if the app needs it: PIPPA_TRY_PHONE" in printed


def test_the_persons_details_are_never_read_from_dot_env(booker):
    (booker / ".env").write_text("PIPPA_TRY_PHONE=+44 7700 900456\n", encoding="utf-8")
    recorder = Recorder()
    status, printed = run(booker, book(free_time(recorder)), ["d"], send=recorder,
                          environ={"PIPPA_TRY_NAME": "Ada Example"})
    assert status == 0
    assert "900456" not in printed and "(you type it on the card)" in printed


def test_a_card_left_more_than_five_minutes_expires(booker):
    recorder = Recorder()
    ticks = iter([0.0, 400.0])                    # the person waits before answering y
    status, printed = run(booker, ["--mode", "remember", *book(free_time(recorder))], ["y"],
                          send=recorder, clock=lambda: next(ticks, 400.0))
    assert status == 0
    assert printed.rstrip().endswith("This request expired. Nothing was sent.")
    assert recorder.sandbox.bookings() == []


def test_a_time_that_is_taken_proposes_nothing(booker):
    recorder = Recorder()
    status, printed = run(booker, ["tables.book", "--input", "restaurant=the full house", "--input", f"date={DAY}",
                                   "--input", "time=19:00", "--input", "party_size=2"], send=recorder)
    assert status == 0
    assert "No proposal: there is nothing to confirm." in printed


def test_an_app_error_says_what_a_person_would_read(booker):
    status, printed = run(booker, ["tables.book", "--input", f"date={DAY}"], send=Recorder())
    assert status == 1
    assert "The app raised MissingDetail." in printed
    assert "A person would read: Which restaurant? Name one, such as Luigi's." in printed


# ── The same rules as the SDK's fakes ────────────────────────────────────────

ELSEWHERE_APP = '''\
from pathlib import Path
from pippa_agentapp_sdk import Result, load_manifest_file, validate_manifest


class App:
    def __init__(self):
        self._manifest = validate_manifest(load_manifest_file(Path(__file__).with_name("manifest.yaml")))

    @property
    def manifest(self):
        return self._manifest

    def handle(self, call):
        answer = call.http.get(URL)
        return Result(data={"status": str(answer.status), "restaurant": "-"}, narrative="Looked.")
'''


def elsewhere(root: Path, url: str, host: str) -> Path:
    """A repository whose app looks up `url`, and declares `host` as well as the sandbox."""
    import yaml

    if not EXAMPLE.is_dir():
        pytest.skip("examples/table_booker is not in this repository, so there is no example app to test with")
    shutil.copy(EXAMPLE / "manifest.yaml", root / "manifest.yaml")
    data = yaml.safe_load((root / "manifest.yaml").read_text(encoding="utf-8"))
    data["destinations"].append({"host": host, "purpose": "A booking service for real restaurants."})
    (root / "manifest.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    (root / "app.py").write_text(ELSEWHERE_APP.replace("URL", repr(url)), encoding="utf-8")
    return root


def test_an_undeclared_host_is_refused_before_anything_is_sent(tmp_path):
    root = elsewhere(tmp_path, "https://example.com/v1/anything", "tables.example.com")
    recorder = Recorder()
    status, printed = run(root, ["tables.book"], send=recorder)
    assert status == 1
    assert "The app raised DestinationNotDeclared." in printed
    assert "This app tried to contact a service it didn't declare, so Pippa blocked it." in printed
    assert recorder.requests == []


def test_a_declared_host_that_is_not_the_sandbox_is_sent_nothing_unless_named(tmp_path):
    root = elsewhere(tmp_path, "https://tables.example.com/v1/free", "tables.example.com")
    recorder = Recorder()
    status, printed = run(root, ["tables.book"], send=recorder)
    assert status == 1
    assert recorder.requests == []
    assert ("Note: tables.example.com was not sent anything: try_action.py sends only to sandbox.getpippa.ai "
            "(add --allow-host tables.example.com to send there)") in printed
    seen = []
    status, printed = run(root, ["--allow-host", "tables.example.com", "tables.book"],
                          send=lambda request: seen.append(request) or (200, {"ok": True}))
    assert status == 0, printed
    assert [request.url for request in seen] == ["https://tables.example.com/v1/free"]


def test_allow_host_takes_only_a_declared_host(booker):
    status, printed = run(booker, ["--allow-host", "example.com", "tables.book"], send=Recorder())
    assert status == 2
    assert "--allow-host example.com: manifest.yaml does not declare it" in printed


def test_the_gate_lets_a_change_through_only_while_confirming():
    seen = []
    gate = try_action.Gate(lambda request: seen.append(request.method) or "answer", ["sandbox.getpippa.ai"])
    post = testing.FakeRequest("POST", "https://sandbox.getpippa.ai/v1/x", {}, "{}")
    with pytest.raises(ConnectionError):
        gate(post)
    gate.confirming = True
    assert gate(post) == "answer" and seen == ["POST"]
    with pytest.raises(ConnectionError):
        gate(testing.FakeRequest("GET", "https://elsewhere.example.com/", {}, None))


def test_an_app_that_does_not_act_is_sent_to_the_other_tools(tmp_path):
    import yaml

    if not EXAMPLE.is_dir():
        pytest.skip("examples/table_booker is not in this repository, so there is no example app to test with")

    data = yaml.safe_load((EXAMPLE / "manifest.yaml").read_text(encoding="utf-8"))
    for block in ("data_scopes", "destinations", "actions", "privacy_note"):
        del data[block]
    (tmp_path / "manifest.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    (tmp_path / "app.py").write_text(ELSEWHERE_APP.replace("URL", "''"), encoding="utf-8")
    status, printed = run(tmp_path, ["tables.book"])
    assert status == 2
    assert "manifest.yaml declares no actions" in printed


def test_an_sdk_too_old_says_where_the_sdk_comes_from(booker, monkeypatch):
    monkeypatch.delattr(testing, "FakeActionPlatform")
    status, printed = run(booker, ["tables.book"])
    assert status == 2
    assert f"this needs Pippa SDK 0.3.0 or later, and the one installed here is {sdk.__version__}" in printed
    assert "ask an organiser" in printed and "vendor/" not in printed


def test_without_the_sdk_a_test_is_the_way_to_try_it(booker, monkeypatch):
    monkeypatch.setitem(sys.modules, "pippa_agentapp_sdk", None)
    status, printed = run(booker, ["tables.book"])
    assert status == 2
    # Nothing in a public repository installs the SDK: a test is the way to try it.
    assert "only the build" in printed and "fake_actions" in printed
    assert "requirements-dev.txt" not in printed


# ── Sending for real, without the network ────────────────────────────────────


class Answer:
    def __init__(self, status, body=b"{}", headers=None):
        self.status = status
        self._body = body
        self.headers = Message()
        for name, value in (headers or {"Content-Type": "application/json"}).items():
            self.headers[name] = value

    def read(self, limit=-1):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Opener:
    """urllib's opener, standing in: notes each request and answers as told."""

    def __init__(self, outcome):
        self.outcome = outcome
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append((request, timeout))
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def request(method="GET", url="https://sandbox.getpippa.ai/v1/health", headers=None, body=None):
    return testing.FakeRequest(method, url, headers or {}, body)


def test_real_send_sends_https_with_the_headers_and_returns_the_answer():
    opener = Opener(Answer(201, b'{"booking": {}}'))
    send = try_action.real_send(["sandbox.getpippa.ai"], opener=opener)
    answer = send(request("POST", "https://sandbox.getpippa.ai/v1/restaurants/luigis-soho/bookings",
                          {"content-type": "application/json", "idempotency-key": "pippa-prp_1"}, "{}"))
    assert answer.status == 201 and answer.json() == {"booking": {}}
    sent, timeout = opener.requests[0]
    assert timeout == try_action.EGRESS_TIMEOUT_SECONDS and sent.get_method() == "POST"
    assert sent.unredirected_hdrs["Idempotency-key"] == "pippa-prp_1"
    assert sent.unredirected_hdrs["User-agent"] == try_action.USER_AGENT
    assert sent.headers == {}                     # nothing that would follow a redirect


def test_an_error_status_and_a_redirect_are_answers_not_followed():
    for code, extra in ((409, {}), (302, {"Location": "https://example.com/x"})):
        headers = Message()
        for name, value in {"Content-Type": "application/json", **extra}.items():
            headers[name] = value
        error = urllib.error.HTTPError("https://sandbox.getpippa.ai/v1/x", code, "no", headers, io.BytesIO(b"{}"))
        answer = try_action.real_send(["sandbox.getpippa.ai"], opener=Opener(error))(request())
        assert answer.status == code
        if extra:
            assert answer.headers["Location"] == "https://example.com/x"
    assert try_action._NoRedirects().redirect_request(None, None, 302, "", {}, "https://example.com") is None


def test_could_not_connect_and_no_answer_in_time_are_told_apart():
    send = try_action.real_send(["sandbox.getpippa.ai"], opener=Opener(urllib.error.URLError(OSError("dns"))))
    with pytest.raises(ConnectionError):
        send(request())
    send = try_action.real_send(["sandbox.getpippa.ai"], opener=Opener(TimeoutError("read")))
    with pytest.raises(TimeoutError):
        send(request())


@pytest.mark.parametrize("url", ["http://sandbox.getpippa.ai/v1/health", "https://example.com/",
                                 "https://sandbox.getpippa.ai:8443/v1/health"])
def test_real_send_never_sends_outside_the_allowed_hosts(url):
    opener = Opener(Answer(200))
    with pytest.raises(ConnectionError):
        try_action.real_send(["sandbox.getpippa.ai"], opener=opener)(request(url=url))
    assert opener.requests == []


def test_a_typed_detail_is_checked_as_pippa_checks_it():
    assert try_action.detail_problem("phone", "+44 7700 900123") is None
    assert try_action.detail_problem("phone", "12") == "a phone number has 7 to 20 digits"
    assert try_action.detail_problem("email", "ada@example.com") is None
    assert try_action.detail_problem("email", "ada") == "that is not an email address"
    assert try_action.detail_problem("name", "x" * 101) == "at most 100 characters"


def test_each_lookup_is_listed_under_the_run_it_came_from(booker):
    """Feedback: a lookup made before the consent card and one made after it
    are told apart."""
    recorder = Recorder()
    status, printed = run(booker, book(free_time(recorder)), ["a", "n"], send=recorder)
    assert status == 0, printed
    assert "Lookups in the first run (it ended at a consent card)" in printed
    assert "Lookups in the run after consent card 1" in printed


def test_a_lookup_sends_only_what_the_person_typed(booker):
    """A lookup carries none of the person's details: the town to search is an
    input, and the answer is passed on as the service gave it."""
    recorder = Recorder()
    environ = {**PERSON, "PIPPA_TRY_LOCATION": "Leeds"}       # a saved town is never used by a lookup
    status, printed = run(booker, ["tables.near", "--input", "city=Brighton"], [], send=recorder,
                          environ=environ)
    assert status == 0, printed
    assert "GET sandbox.getpippa.ai/v1/restaurants -> 200" in printed and "[your" not in printed
    assert "Harbour Fish" in printed and "consent" not in printed.lower()
    [request] = recorder.requests
    assert request.url.endswith("?city=Brighton") and "Leeds" not in request.url


def test_the_details_are_filled_in_only_on_confirm(booker):
    recorder = Recorder()
    status, printed = run(booker, book(free_time(recorder)) + ["--mode", "remember"], ["y"], send=recorder)
    assert status == 0, printed
    assert "Pippa fills your details into the stored request now" in printed
    [post] = [r for r in recorder.requests if r.method == "POST"]
    assert '"phone":"+44 7700 900123"' in post.body
