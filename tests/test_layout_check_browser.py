"""tests/layout_check.py stops the browser it starts. Edge may start itself again under the process the check launched
(its compatibility relaunch) and that process then exits, so stopping the launched process id alone left a headless
Edge running after every run, holding its debugging port and its profile (Dec 21, 2026).

Nothing here starts a browser or a server: stand-ins answer for them.
"""
from __future__ import annotations

import json
import sys

from roundup import config as C

sys.path.insert(0, str(C.ROOT / "tests"))
import layout_check as lc  # noqa: E402

PROCESSES = {"processInfo": [{"type": "renderer", "id": 11}, {"type": "browser", "id": 4200},
                             {"type": "GPU", "id": 12}]}


class FakeCDP:
    """The browser's DevTools connection: what was sent, and the answers given."""

    def __init__(self, answers: dict | None = None):
        self.sent: list[str] = []
        self.closed = False
        self.answers = answers or {}

    def send(self, method: str, params: dict | None = None, timeout: float = 60) -> dict:
        self.sent.append(method)
        answer = self.answers.get(method, {})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self) -> None:
        self.closed = True


class Handed:
    """The process launched, which handed over to the browser it started again and exited."""

    pid = 4100

    def poll(self) -> int:
        return 0


def _browser(tmp_path) -> lc.Browser:
    b = lc.Browser("msedge.exe", 9611, tmp_path / "profile")
    b.cdp, b.proc, b.pid = FakeCDP(), Handed(), 4200
    return b


def test_the_browser_gives_its_own_process_id():
    assert lc.browser_pid(FakeCDP({"SystemInfo.getProcessInfo": PROCESSES})) == 4200
    assert lc.browser_pid(FakeCDP({"SystemInfo.getProcessInfo": lc.CDPError("not here")})) == 0
    assert lc.browser_pid(FakeCDP({"SystemInfo.getProcessInfo": {}})) == 0


def test_starting_the_browser_keeps_its_own_process_id(monkeypatch, tmp_path):
    cdp = FakeCDP({"SystemInfo.getProcessInfo": PROCESSES})
    monkeypatch.setattr(lc, "_port_free", lambda port: True)
    monkeypatch.setattr(lc.subprocess, "Popen", lambda *a, **kw: Handed())
    monkeypatch.setattr(lc, "_get", lambda url, timeout=2.0: json.dumps(
        {"webSocketDebuggerUrl": "ws://127.0.0.1:9611/devtools/browser/x", "User-Agent": "HeadlessChrome/1"}))
    monkeypatch.setattr(lc, "CDP", lambda url: cdp)
    b = lc.Browser("msedge.exe", 9611, tmp_path / "profile")
    b.start()
    assert b.pid == 4200 and b.proc.pid == 4100


def test_stopping_closes_the_browser_and_stops_it_by_its_own_id_while_it_holds_the_port(monkeypatch, tmp_path):
    stopped: list[int] = []
    monkeypatch.setattr(lc, "_stop_pid", stopped.append)
    monkeypatch.setattr(lc, "_wait_port_free", lambda port, timeout: False)  # still running after Browser.close
    b = _browser(tmp_path)
    b.stop(wait=0)
    assert b.cdp.sent == ["Browser.close"] and b.cdp.closed
    assert stopped == [4200]


def test_a_browser_that_closed_is_not_stopped_again_by_an_id_another_program_may_have_now(monkeypatch, tmp_path):
    stopped: list[int] = []
    monkeypatch.setattr(lc, "_stop_pid", stopped.append)
    monkeypatch.setattr(lc, "_wait_port_free", lambda port, timeout: True)
    b = _browser(tmp_path)
    b.stop(wait=0)
    assert b.cdp.sent == ["Browser.close"] and stopped == []


def test_a_browser_that_wont_answer_is_still_stopped(monkeypatch, tmp_path):
    stopped: list[int] = []
    monkeypatch.setattr(lc, "_stop_pid", stopped.append)
    monkeypatch.setattr(lc, "_wait_port_free", lambda port, timeout: False)
    b = _browser(tmp_path)
    b.cdp = FakeCDP({"Browser.close": TimeoutError("no answer")})
    b.stop(wait=0)
    assert b.cdp.closed and stopped == [4200]
