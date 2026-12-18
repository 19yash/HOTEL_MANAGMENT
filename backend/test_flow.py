import pytest
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import create_engine

import db as d
import main as api
from domain import SOP
from provider import Event, Extraction

M = "Demo manager_001"


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(
        d, "engine", create_engine("sqlite:///" + str(tmp_path / "test.db"))
    )
    monkeypatch.setattr(api, "local", True)
    monkeypatch.setenv("WEBHOOK_SECRET", "test")
    for r in ["QA", "KIT", "MANAGER"]:
        monkeypatch.delenv(r + "_SENDER_ID", raising=False)
    d.meta.create_all(d.engine)
    with d.engine.begin() as c:
        d.seed(c)


def dashboard():
    return api.dashboard(1, M)


def send(
    sender="dev_001", kind="RELEASE", body="302 B42 released", room="302", ref="B42"
):
    f = api.Incoming(
        hotel_id="hotel_001",
        sender_external_id=sender,
        external_message_id=body,
        message=body,
        occurred_at="2027-02-09T16:20:00+05:30",
    )
    result = api.hook(f, BackgroundTasks(), "test")
    if not result["duplicate"]:
        from unittest.mock import patch

        with patch.object(
            api.provider,
            "extract",
            return_value=Extraction(
                events=[Event(kind=kind, rooms=[room], ref=ref, quote=body)]
            ),
        ):
            api.run(result["id"])
    return result


def test_baseline():
    assert [r["status"] for r in dashboard()["rooms"]] == [
        "AVAILABLE",
        "BLOCKED",
        "AVAILABLE",
        "BLOCKED",
        "AVAILABLE",
        "BLOCKED",
        "BLOCKED",
        "EXCLUDED",
    ]


@pytest.mark.parametrize("sender", ["meera_001", "ajay_001", "fake", "rohan_001"])
def test_unauthorized(sender):
    send(sender)
    assert not dashboard()["tasks"]
    assert dashboard()["actions"][0]["decision"] == "Unauthorized sender"


def test_release():
    send()
    assert send()["duplicate"]
    assert dashboard()["rooms"][1]["status"] == "BLOCKED"
    api.review(1, 1, api.Review(approve=True), M)
    assert dashboard()["rooms"][1]["status"] == "AVAILABLE"
    with pytest.raises(HTTPException):
        api.review(1, 1, api.Review(approve=True), M)


def test_stale():
    send()
    send(kind="BLOCK", body="302 B43 broken", ref="B43")
    assert not dashboard()["tasks"]
    assert dashboard()["rooms"][1]["status"] == "BLOCKED"


def test_kit():
    send("meera_001", "KIT_PASS", "304 full kit received", "304", "")
    api.review(1, 1, api.Review(approve=True), M)
    assert dashboard()["rooms"][3]["status"] == "AVAILABLE"


def test_check():
    f = api.Form(items=dict.fromkeys(SOP["KIT"], True), version=0)
    with pytest.raises(HTTPException):
        api.submit(1, 4, f, M)
    api.submit(1, 4, f, "Demo meera_001")
    assert dashboard()["rooms"][3]["status"] == "AVAILABLE"


def test_autoblock():
    send(kind="BLOCK", room="301", body="301 D01 door failed", ref="D01")
    assert dashboard()["rooms"][0]["status"] == "BLOCKED"


def test_reject():
    send()
    api.review(1, 1, api.Review(approve=False, reason="Check again"), M)
    assert not dashboard()["tasks"]
    assert dashboard()["rooms"][1]["status"] == "BLOCKED"


@pytest.mark.parametrize(
    "provider,host",
    [("gemini", "generativelanguage.googleapis.com"), ("custom", "example.test")],
)
def test_provider(monkeypatch, provider, host):
    import httpx

    monkeypatch.setenv("AI_PROVIDER", provider)
    monkeypatch.setenv("AI_MODEL", "demo")
    monkeypatch.setenv("AI_API_KEY", "test")
    monkeypatch.setenv(
        "AI_BASE_URL", "https://example.test/v1" if provider == "custom" else ""
    )

    def fake(url, **kw):
        assert httpx.URL(url).host == host
        content = Extraction(
            events=[Event(kind="INFO", rooms=[], quote="hello")]
        ).model_dump_json()
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": content}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake)
    assert api.provider.extract("hello", {}).events[0].kind == "INFO"


def test_missing_ref():
    send(
        kind="BLOCK",
        body="QA verification V305: Room 305 door lock failed.",
        room="305",
        ref="",
    )
    assert dashboard()["rooms"][4]["issues"][0]["ref"] == "V305"


def test_configured_senders(monkeypatch):
    monkeypatch.setenv("QA_SENDER_ID", "external-qa")
    assert d.resolve_sender("external-qa") == "dev_001"
    assert d.resolve_sender("dev_001") != "dev_001"


def test_manager_hold():
    f = api.ManagerDecision(action="BLOCK", reason="  Final walkthrough  ", version=0)
    with pytest.raises(HTTPException):
        api.override(1, 1, f, "Demo dev_001")
    with pytest.raises(HTTPException):
        api.override(1, 1, f.model_copy(update={"reason": "   "}), M)
    assert api.override(1, 1, f, M)["status"] == "BLOCKED"
    with pytest.raises(HTTPException):
        api.override(1, 1, f, M)
    api.submit(
        1, 1, api.Form(items=dict.fromkeys(SOP["QA"], True), version=1), "Demo dev_001"
    )
    assert dashboard()["rooms"][0]["status"] == "BLOCKED"
    assert (
        api.override(
            1, 1, api.ManagerDecision(action="RELEASE", reason="Verified", version=2), M
        )["status"]
        == "AVAILABLE"
    )
    assert dashboard()["rooms"][0]["decisions"][1]["reason"] == "Final walkthrough"


def test_manager_release_expires():
    f = api.ManagerDecision(action="RELEASE", reason="Demo exception", version=0)
    with pytest.raises(HTTPException):
        api.override(1, 2, f, M)
    f.acknowledge = True
    with pytest.raises(HTTPException):
        api.override(1, 8, f, M)
    assert api.override(1, 2, f, M)["status"] == "AVAILABLE"
    r = dashboard()["rooms"][1]
    assert r["override"] == "RELEASE" and r["issues"][0]["state"] == "REPAIR_REPORTED"
    send(kind="BLOCK", body="302 D11 broken", ref="D11")
    assert dashboard()["rooms"][1]["status"] == "BLOCKED"


def test_sample_checklists():
    from seed_demo_items import populate

    rooms = dashboard()["rooms"]
    assert all(
        {x["kind"] for x in r["history"] if len(x["items"]) == 5} == {"QA", "KIT"}
        for r in rooms
    )
    assert not next(x for x in rooms[3]["history"] if x["ref"] == "K04")["items"][
        "Bedside lamp"
    ]
    with d.engine.begin() as c:
        d.update(c, d.checks, 1, items={})
        assert populate(c) == 1
        assert populate(c) == 0
    send("meera_001", "KIT_PASS", "304 full kit received", "304", "")
    api.review(1, 1, api.Review(approve=True), M)
    assert dashboard()["rooms"][3]["history"][0]["items"] == {}


@pytest.mark.parametrize("sender", ["dev_001", "meera_001"])
def test_site_chat(sender):
    data = api.SiteUpdate(message="Room 304 update", request_id="test-update-1")
    bg = BackgroundTasks()
    with pytest.raises(HTTPException):
        api.site_chat(1, data, bg, M)
    auth = "Demo " + sender
    sent = api.site_chat(1, data, bg, auth)
    assert api.site_chat(1, data, bg, auth)["duplicate"]
    assert len(bg.tasks) == 1
    msg = dashboard()["messages"][0]
    assert (
        msg["sender"] == sender
        and msg["id"] == sent["id"]
        and msg["source"] == "SITE_UI"
    )
    assert api.dashboard(1, auth)["messages"][0]["mine"]
    assert not api.dashboard(
        1, "Demo " + ("dev_001" if sender == "meera_001" else "meera_001")
    )["messages"][0]["mine"]
    with pytest.raises(ValueError):
        api.SiteUpdate(message="test", request_id="test-update-2", sender="dev_001")


@pytest.mark.parametrize("sender,kind", [("dev_001", "QA"), ("meera_001", "KIT")])
def test_separate_actions(sender, kind):
    auth = "Demo " + sender
    before = dashboard()["rooms"][0]
    f = api.Observation(severity="COSMETIC", description="Label", version=0)
    with pytest.raises(HTTPException):
        api.report_issue(1, 1, f, M)
    api.report_issue(1, 1, f, auth)
    room = dashboard()["rooms"][0]
    assert room["status"] == "AVAILABLE" and room["history"] == before["history"]
    f.severity = "BLOCKING"
    api.report_issue(1, 1, f, auth)
    room = dashboard()["rooms"][0]
    assert room["status"] == "BLOCKED" and room["history"] == before["history"]
    key = next(i["id"] for i in room["issues"] if i["severity"] == "BLOCKING")
    with pytest.raises(HTTPException):
        api.resolve(1, 1, key, 1, "Demo meera_001")
    api.resolve(1, 1, key, 1, "Demo dev_001")
    assert dashboard()["rooms"][0]["status"] == "AVAILABLE"
    change = api.Form(items={SOP[kind][0]: False}, version=2, partial=True)
    api.submit(1, 1, change, auth)
    room = dashboard()["rooms"][0]
    assert room["status"] == "BLOCKED" and room["history"][1:] == before["history"]
    assert len(room["history"][0]["items"]) == 5


def test_display_names():
    with d.engine.begin() as c:
        d.update(
            c, d.users, d.one(c, d.users, sender="dev_001").id, name="QA test user"
        )
    data = dashboard()
    room = data["rooms"][1]
    assert room["owners"] == ["QA test user"]
    assert room["reasons"] == ["Check the repair and close B42 if fixed."]
    assert (
        next(m for m in data["messages"] if m["sender"] == "dev_001")["sender_name"]
        == "QA test user"
    )


def test_issue_list_and_assignment():
    with pytest.raises(HTTPException):
        api.issue_list(1, "Demo dev_001")
    listing = api.issue_list(1, M)
    assert len(listing["issues"]) == 3
    g = next(i for i in listing["issues"] if i["ref"] == "G19")
    assert g["rooms"] == ["306", "307"] and g["possible"] and g["evidence"]
    f = api.Assignment(user_id=2, revision=0)
    with pytest.raises(HTTPException):
        api.assign_issue(1, g["id"], f, "Demo meera_001")
    api.assign_issue(1, g["id"], f, M)
    with pytest.raises(HTTPException):
        api.assign_issue(1, g["id"], f, M)
    g = next(i for i in api.issue_list(1, M)["issues"] if i["ref"] == "G19")
    assert g["assignee"] == 2 and g["events"][-1]["event"] == "Assigned"
    assert dashboard()["rooms"][5]["status"] == "BLOCKED"


def test_issue_resolution_history():
    key = next(i["id"] for i in api.issue_list(1, M)["issues"] if i["ref"] == "B42")
    api.resolve(1, 2, key, 0, "Demo dev_001", api.Resolution(note="Door retested"))
    issue = next(i for i in api.issue_list(1, M)["issues"] if i["id"] == key)
    assert issue["state"] == "RESOLVED" and issue["resolved"] and issue["reported"]
    assert issue["events"][-1]["note"] == "Door retested"


@pytest.mark.parametrize("order", [("QA", "KIT"), ("KIT", "QA")])
def test_fresh_room_both_orders(order):
    with d.engine.begin() as c:
        room = d.add(c, d.rooms, hotel=1, number="401", floor=4, details={})
        rid = d.add(c, d.hand, room=room, scope="tonight")
    roles = {"QA": "Demo dev_001", "KIT": "Demo meera_001"}

    def current():
        return next(r for r in dashboard()["rooms"] if r["id"] == rid)

    assert current()["history"] == []
    api.report_issue(
        1,
        rid,
        api.Observation(version=0, severity="COSMETIC", description="Label"),
        roles[order[0]],
    )
    assert current()["status"] == "PENDING_INSPECTION"
    for index, role in enumerate(order):
        form = api.Form(items=dict.fromkeys(SOP[role], True), version=index)
        api.submit(1, rid, form, roles[role])
        assert current()["status"] == (
            "PENDING_INSPECTION" if index == 0 else "AVAILABLE"
        )
    assert len(current()["history"]) == 2


def test_blocked_before_checklists():
    with d.engine.begin() as c:
        room = d.add(c, d.rooms, hotel=1, number="402", floor=4, details={})
        rid = d.add(c, d.hand, room=room, scope="tonight")
    api.report_issue(
        1,
        rid,
        api.Observation(version=0, severity="BLOCKING", description="Broken latch"),
        "Demo meera_001",
    )
    for version, (role, actor) in enumerate(
        [("QA", "Demo dev_001"), ("KIT", "Demo meera_001")], 1
    ):
        api.submit(
            1,
            rid,
            api.Form(items=dict.fromkeys(SOP[role], True), version=version),
            actor,
        )
    r = next(r for r in dashboard()["rooms"] if r["id"] == rid)
    assert r["status"] == "BLOCKED" and r["QA"] == r["KIT"] == "PASSED"


@pytest.mark.parametrize("first", ["QA_PASS", "RELEASE", "RETEST"])
def test_same_message_release(first):
    from domain import process

    quote = (
        "Door latch works." if first == "RETEST" else "Room 302 QA inspection passed."
    )
    release = "I explicitly release B42 for room 302."
    mid = api.hook(
        api.Incoming(
            hotel_id="hotel_001",
            sender_external_id="dev_001",
            external_message_id="multi",
            message=quote + " " + release,
            occurred_at="2027-02-09T16:20:00+05:30",
        ),
        BackgroundTasks(),
        "test",
    )["id"]
    with d.engine.begin() as c:
        process(
            c,
            d.one(c, d.messages, id=mid),
            Extraction(
                events=[
                    Event(kind="QA_PASS", quote=quote, rooms=["302"]),
                    Event(kind="RELEASE", ref="B42", quote=release, rooms=["302"]),
                ]
            ),
        )
    pending = {t["event"]["payload"]["kind"]: t["id"] for t in dashboard()["tasks"]}
    if first == "RETEST":
        assert list(pending) == ["RELEASE"]
    else:
        api.review(1, pending.pop(first), api.Review(approve=True), M)
        assert len(dashboard()["tasks"]) == 1
    api.review(1, next(iter(pending.values())), api.Review(approve=True), M)
    assert dashboard()["rooms"][1]["status"] == "AVAILABLE"
