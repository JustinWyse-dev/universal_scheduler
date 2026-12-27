"""Change requests move on (Prepare files: roundup/views/prepare.py, roundup/exports/change_requests.py).

A request waits to go until a file carries it. Making the file sends it ("Requested": Sent, waiting on
Salesforce's admin), so the next file never carries it again; the program manager then marks what the admin
said (Done in Salesforce, Turned down) or sends it again. These are Roundup's own records: Roundup never applies a
change. The pages run on the invented sample, with data/raw/ pointed at an empty folder and the clock pinned.
"""
from __future__ import annotations

import html
import io
import re
from datetime import date, datetime

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, ui
from roundup.exports import change_requests as crq

from .conftest import ev, events
from .test_pages import errors, run_page
from .test_todo import context

PM = "Program manager"
NOW = datetime(2026, 12, 9, 10, 0)  # a Wednesday morning inside the sample's dates
MARKS = ("Done in Salesforce", "Turned down", "Send again")


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)  # never the real time of day


def _every(monkeypatch):
    """Prepare files for a program manager of every program (My programs empty: every change request shows; a
    program manager with programs picked sees only theirs, tests/test_prepare_review.py)."""
    from streamlit.testing.v1 import AppTest

    from .test_pages import RUNNER
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "prepare")
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = PM
    at.session_state["view_depts"] = []
    at.run()
    return at


def _store(at):
    return at.session_state["_rb_store_sample"]


def _texts(at) -> str:
    """What a reader sees: the page's words, without tags or escapes, with plain spaces."""
    words = " ".join([m.value for m in at.markdown] + [c.value for c in at.caption])
    return html.unescape(re.sub(r"<[^>]+>", "", words)).replace("\u00a0", " ").replace("\u2060", "")


def _buttons(at, label: str) -> list:
    return [b for b in at.button if b.label == label]


def _make(at):
    """Check again and make the change-request file."""
    at.button(key="cr-make").click().run()
    assert errors(at) == []
    return at


def _file(at) -> pd.DataFrame:
    return pd.read_csv(io.BytesIO(at.session_state["_rb_made_cr"]["csv"]), dtype=str, keep_default_na=False)


def _lines(db, target: str) -> list[str]:
    """What a booking's details say of the change requests on it (ui.plan_lines)."""
    ctx = context(db, PM, evs=events(ev("Sample offering", event_id="offer", source="portal", source_id=target)))
    return [words for _, words in ui.plan_lines(ctx.by_id["offer"], ctx) if words.startswith("Change request")]


def test_making_the_file_sends_each_request_waiting_to_go_once(monkeypatch):
    at = _every(monkeypatch)
    assert errors(at) == []
    db = _store(at)
    waiting = db.rows("change_requests")
    assert len(waiting) >= 2 and set(waiting["status"]) == {"Proposed"}  # the invented seed's
    assert len(_buttons(at, "Withdraw")) == len(waiting) and not any(_buttons(at, m) for m in MARKS)
    assert "Nothing sent is waiting on Salesforce's admin." in _texts(at)

    _make(at)
    assert set(db.rows("change_requests")["status"]) == {crq.SENT}
    made = _file(at)
    assert sorted(made["Target_Record_Id__c"]) == sorted(waiting["target_record_id"])
    assert set(made["Status__c"]) == {"Proposed"}  # what the file asks Salesforce's admin; Roundup's record says sent
    name = at.session_state["_rb_made_cr"]["meta"]["file"]
    sent = db.rows("audit_log", table_name="change_requests", action="sent")
    assert sorted(sent["record_id"].astype(int)) == sorted(waiting["id"].astype(int))
    assert all(s.startswith(f"Sent in {name}: ") for s in sent["summary"])
    assert list(db.rows("export_batches")["kind"]) == ["change_requests"]

    text = _texts(at)
    assert "No change requests waiting to go." in text
    assert f"The {len(waiting)} change requests in this file are now under “Sent, waiting on Salesforce's admin”." \
        in text
    assert at.button(key="cr-make").disabled  # nothing is left for a second file
    assert not _buttons(at, "Withdraw")
    assert all(len(_buttons(at, m)) == len(waiting) for m in MARKS)
    again = crq.build(db.rows("change_requests"), {})
    assert not again.ok and [p.message for p in again.stops] == ["No change requests waiting to go."]
    # Each one sent says when, and stays in the booking's details until it's marked.
    assert text.count("Sent Wed Dec 9, 10:00 AM") == len(waiting)
    assert _lines(db, waiting.iloc[0]["target_record_id"]) == [
        f"Change request: {waiting.iloc[0]['type']} (sent, waiting on Salesforce's admin)"]


def test_done_in_salesforce_and_turned_down_close_a_request(monkeypatch):
    at = _make(_every(monkeypatch))
    db = _store(at)
    first, second = db.rows("change_requests").to_dict("records")[:2]
    _buttons(at, "Done in Salesforce")[0].click().run()
    assert errors(at) == []
    assert db.get("change_requests", first["id"])["status"] == "Done"
    assert _lines(db, first["target_record_id"]) == []  # gone from the booking's details
    assert f"Done in Salesforce: {first['type'].lower()} on " in _texts(at)
    _buttons(at, "Turned down")[0].click().run()  # the first left is the second
    assert errors(at) == []
    assert db.get("change_requests", second["id"])["status"] == "Rejected"
    assert _lines(db, second["target_record_id"]) == []
    assert "Turned down: " in _texts(at) and "Nothing sent is waiting on Salesforce's admin." in _texts(at)
    log = db.rows("audit_log", table_name="change_requests")
    assert list(log["action"])[-2:] == ["done", "rejected"]
    assert not any(_buttons(at, m) for m in MARKS) and not _buttons(at, "Withdraw")


def test_send_again_puts_a_request_back_for_the_next_file(monkeypatch):
    """A file never uploaded, say: Send again puts its request under Waiting to go, and the next file carries
    that one only."""
    at = _make(_every(monkeypatch))
    db = _store(at)
    first, second = db.rows("change_requests").to_dict("records")[:2]
    _buttons(at, "Send again")[0].click().run()
    assert errors(at) == []
    assert db.get("change_requests", first["id"])["status"] == "Proposed"
    assert db.get("change_requests", second["id"])["status"] == crq.SENT
    assert "Back under Waiting to go: " in _texts(at)
    assert len(_buttons(at, "Withdraw")) == 1 and len(_buttons(at, "Send again")) == 1
    assert not at.button(key="cr-make").disabled
    _make(at)
    assert list(_file(at)["Target_Record_Id__c"]) == [first["target_record_id"]]
    assert "The change request in this file is now under “Sent, waiting on Salesforce's admin”." in _texts(at)
    assert set(db.rows("change_requests")["status"]) == {crq.SENT}
    assert len(db.rows("export_batches")) == 2
    assert db.rows("audit_log", table_name="change_requests", action="reopened")["record_id"].astype(int).tolist() \
        == [int(first["id"])]


@pytest.mark.parametrize("role", ["Volunteer team", "Leadership"])
def test_a_role_that_cant_send_change_requests_sees_none_of_it(monkeypatch, role):
    at = _make(_every(monkeypatch))
    assert set(_store(at).rows("change_requests")["status"]) == {crq.SENT}
    other = run_page(monkeypatch, "prepare", role)
    assert errors(other) == []
    assert "Change requests" not in [t.label for t in other.tabs]
    labels = {b.label for b in other.button}
    assert not labels & {*MARKS, "Withdraw"} and "cr-make" not in {b.key for b in other.button}
    assert "Sent, waiting on Salesforce's admin" not in _texts(other)


def test_the_second_click_of_a_double_click_makes_nothing_new(monkeypatch):
    """Check again and make the file, clicked twice before the page is drawn again: the second click arrives with
    the preview the first one made its file from, so it makes nothing new and keeps the download. A change request
    file would otherwise be refused (its requests were just sent) and its download dropped."""
    at = _make(_every(monkeypatch))
    made = at.session_state["_rb_made_cr"]
    at.session_state["_rb_make_cr"] = made["token"]  # what the second click's callback leaves (prepare._want_file)
    at.run()
    assert errors(at) == []
    assert at.session_state["_rb_made_cr"]["meta"]["file"] == made["meta"]["file"]
    assert list(_store(at).rows("export_batches")["kind"]) == ["change_requests"]
    assert "That file is made: download it below." in _texts(at)
    assert "can't be made now" not in _texts(at) and at.get("download_button")


def test_a_file_made_again_on_purpose_is_a_new_file(monkeypatch):
    """Once the page is drawn again, Check again and make the file makes a new file, even one just like the last:
    the volunteer file twice, or a change-request file again after Send again on everything in it (a file never
    uploaded, say), which sends its requests again."""
    at = run_page(monkeypatch, "prepare", "Volunteer team")
    at.date_input(key="hoc_to").set_value(date(2026, 12, 14)).run()  # before the planted horse conflicts
    assert errors(at) == []
    at.button(key="hoc-make").click().run()
    at.button(key="hoc-make").click().run()
    assert errors(at) == []
    assert list(_store(at).rows("export_batches")["kind"]) == ["hoc", "hoc"]

    at = _make(_every(monkeypatch))
    db = _store(at)
    for _ in range(len(db.rows("change_requests"))):
        _buttons(at, "Send again")[0].click().run()
    assert set(db.rows("change_requests")["status"]) == {"Proposed"}
    _make(at)
    assert set(db.rows("change_requests")["status"]) == {crq.SENT}
    assert list(db.rows("export_batches")["kind"]) == ["hoc", "hoc", "change_requests", "change_requests"]
    assert "That file is made" not in _texts(at)
