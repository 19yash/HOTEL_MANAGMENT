from typing import Literal
import logging
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from secrets import compare_digest, token_hex

import httpx
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select

import db as d
import hosted
from domain import roster, SOP, apply, board, defect, process, refresh, validate
from provider import Event, provider


@asynccontextmanager
async def lifespan(app):
    if d.hosted:
        hosted.validate()
        shutdown = hosted.start_worker(run)
        try:
            yield
        finally:
            shutdown()
        return
    d.initialize()
    with d.engine.begin() as c:
        for hotel in d.rows(c, d.hotels):
            for r in board(c, hotel["id"]).values():
                d.update(c, d.hand, r["id"], status=r["status"])
    yield


app = FastAPI(
    lifespan=lifespan,
    docs_url=None if d.hosted else "/docs",
    redoc_url=None if d.hosted else "/redoc",
)


@app.get("/healthz")
def health():
    return {"status": "ok"}


if not d.hosted:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")],
        allow_headers=["*"],
        allow_methods=["GET", "POST"],
    )
local = not d.hosted and os.getenv("LOCAL_DEMO", "false").lower() == "true"


if local:
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    from starlette.responses import PlainTextResponse

    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    )

    @app.middleware("http")
    async def loopback_only(request, call_next):
        if not request.client or request.client.host not in (
            "127.0.0.1",
            "::1",
            "testclient",
        ):
            return PlainTextResponse("Local demo only", status_code=403)
        return await call_next(request)


def require(ok, msg="Forbidden", code=403):
    if not ok:
        raise HTTPException(code, msg)


def identity(c, auth):
    if local and auth.startswith("Demo "):
        u = d.one(c, d.users, sender=auth[5:])
    else:
        base = os.getenv("SUPABASE_URL")
        require(base and auth.startswith("Bearer "), "Sign in", 401)
        res = httpx.get(
            base + "/auth/v1/user",
            headers={"Authorization": auth, "apikey": os.environ["SUPABASE_ANON_KEY"]},
        )
        require(res.is_success)
        uid = res.json()["id"]
        if d.hosted:
            sender = hosted.role_map().get(uid)
            require(sender, "Account is not assigned to Lyor")
            u = d.one(c, d.users, sender=sender)
        else:
            u = d.one(c, d.users, auth_id=uid)
    require(u)
    return u


def access(c, auth, h, roles=("MANAGER",)):
    u = identity(c, auth)
    r = d.role(c, h, u.sender)
    require(r in roles)
    return u, r


def lock(c, h):
    if c.dialect.name == "sqlite":
        c.exec_driver_sql("BEGIN IMMEDIATE")
    require(
        c.execute(select(d.hotels).filter_by(id=h).with_for_update()).first(),
        "Unknown hotel",
        404,
    )


@app.get("/api/config")
def config():
    if local:
        return {"demo": True}
    import re

    require(
        re.fullmatch(
            r"https://[a-z0-9-]+[.]supabase[.]co", os.getenv("SUPABASE_URL", "")
        )
        and os.getenv("SUPABASE_ANON_KEY", "").startswith("sb_publishable_"),
        "Invalid public auth config",
        503,
    )
    return {
        "demo": local,
        "url": os.getenv("SUPABASE_URL"),
        "anon": os.getenv("SUPABASE_ANON_KEY"),
    }


@app.get("/api/hotels")
def hotels(authorization: str = Header()):
    with d.engine.connect() as c:
        u = identity(c, authorization)
        return [
            dict(d.one(c, d.hotels, id=m["hotel"]), role=m["role"], user=u.name)
            for m in d.rows(c, d.members, user_id=u.id)
            if m["role"] in ["QA", "KIT", "MANAGER"]
        ]


@app.get("/api/{h}/dashboard")
def dashboard(h: int, authorization: str = Header()):
    with d.engine.connect() as c:
        u, r = access(c, authorization, h, ["MANAGER", "QA", "KIT"])
        staff = roster(c, h)
        names = {u.sender: u.name for u in staff}
        out = {
            "rooms": list(board(c, h, staff).values()),
            "sop": SOP.get(r, []),
            "tasks": [],
            "messages": [],
            "actions": [],
        }
        msgs = {x["id"]: x for x in d.rows(c, d.messages, hotel=h)}
        for m in msgs.values():
            m["sender_name"] = names.get(m["sender"], m["sender"])
        out["messages"] = sorted(
            msgs.values(), key=lambda m: (m["at"], m["id"]), reverse=True
        )
        if r != "MANAGER":
            out["messages"] = [
                {
                    k: m[k]
                    for k in ("id", "sender", "sender_name", "body", "at", "state")
                }
                | {"mine": m["sender"] == u.sender}
                for m in out["messages"]
            ]
        if r == "MANAGER":
            acts = {
                a["id"]: dict(a, source=msgs[a["message"]])
                for a in d.rows(c, d.actions)
                if a["message"] in msgs
            }
            out["actions"] = list(acts.values())[::-1]
            out["tasks"] = [
                dict(t, event=acts[t["action"]])
                for t in d.rows(c, d.tasks, status="PENDING")
                if t["action"] in acts
            ]
        return out


def editable_room(c, h, rid, version):
    room = next((x for x in board(c, h).values() if x["id"] == rid), None)
    require(
        room
        and room["status"] not in ["BOOKED", "EXCLUDED"]
        and room["version"] == version,
        "Refresh room",
        409,
    )
    # The case runs on a fictional date. Advance from the latest recorded fact.
    last = max(
        [d.ist("2027-02-09 15:45")]
        + [x["at"] for x in room["history"] + room["issues"]]
    )
    at = (datetime.fromisoformat(last) + timedelta(seconds=1)).isoformat()

    return room, at


class Observation(BaseModel, extra="forbid"):
    severity: Literal["BLOCKING", "COSMETIC"]
    description: str = Field(min_length=1, max_length=1000)
    version: int


@app.post("/api/{h}/rooms/{rid}/issues")
def report_issue(h: int, rid: int, f: Observation, authorization: str = Header()):
    with d.engine.begin() as c:
        lock(c, h)
        user, role = access(c, authorization, h, ["QA", "KIT"])
        room, at = editable_room(c, h, rid, f.version)
        require(f.description.strip(), "Enter a description", 422)
        ref = token_hex(3).upper()
        key = defect(c, h, [rid], user.name, f.description.strip(), f.severity, ref, at)
        d.log(
            c,
            h,
            user.sender,
            "Issue reported",
            reported=at,
            issue=key,
            room=room["number"],
            role=role,
            severity=f.severity,
        )
        # Cosmetic observations do not invalidate pending approvals or manager releases.
        if f.severity == "BLOCKING":
            refresh(c, h, [rid], user.sender)
        return {"ref": ref, "status": d.one(c, d.hand, id=rid).status}


class Resolution(BaseModel):
    note: str = Field(max_length=1000)


@app.post("/api/{h}/rooms/{rid}/resolve/{key}")
def resolve(
    h: int,
    rid: int,
    key: int,
    version: int,
    authorization: str = Header(),
    resolution: Resolution | None = None,
):
    with d.engine.begin() as c:
        lock(c, h)
        user, _ = access(c, authorization, h, ["QA"])
        room, at = editable_room(c, h, rid, version)
        issue = next(
            (
                i
                for i in room["issues"]
                if i["id"] == key
                and i["association"] == "CONFIRMED"
                and i["state"] != "RESOLVED"
            ),
            None,
        )
        require(issue, "Issue must be open and confirmed for this room", 409)
        d.update(c, d.issues, key, state="RESOLVED", at=at)
        d.log(
            c,
            h,
            user.sender,
            "Release",
            issue=key,
            room=room["number"],
            note=resolution.note if resolution else "",
        )
        if issue["severity"] == "BLOCKING":
            refresh(c, h, [rid], user.sender)
        return {"status": d.one(c, d.hand, id=rid).status}


class Form(BaseModel):
    partial: bool = False
    items: dict[str, bool]
    blocker: str = ""
    cosmetic: str = ""
    release: list[int] = []
    version: int


@app.post("/api/{h}/check/{rid}")
def submit(h: int, rid: int, f: Form, authorization: str = Header()):
    with d.engine.begin() as c:
        lock(c, h)
        u, r = access(c, authorization, h, ["QA", "KIT"])
        room, at = editable_room(c, h, rid, f.version)
        if f.partial:
            latest = next((x for x in room["history"] if x["kind"] == r), None)
            require(
                latest and latest["items"] and f.items,
                "Complete checklist required",
                422,
            )
            f.items = {**latest["items"], **f.items}
        require(set(f.items) == set(SOP[r]), "Complete checklist", 422)
        for key in f.release:
            require(
                r == "QA"
                and any(
                    i["id"] == key
                    and i["association"] == "CONFIRMED"
                    and i["state"] != "RESOLVED"
                    for i in room["issues"]
                )
            )
            d.update(c, d.issues, key, state="RESOLVED", at=at)
            d.log(c, h, u.sender, "Release", issue=key)
        for desc, sev in [(f.blocker, "BLOCKING"), (f.cosmetic, "COSMETIC")]:
            if desc.strip():
                defect(c, h, [rid], u.name, desc, sev, token_hex(3).upper(), at)
        result = (
            "PASSED" if all(f.items.values()) and not f.blocker.strip() else "FAILED"
        )
        d.add(
            c,
            d.checks,
            handover=rid,
            kind=r,
            items=f.items,
            result=result,
            actor=u.name,
            at=at,
            note=", ".join(k for k, v in f.items.items() if not v),
        )
        refresh(c, h, [rid], u.sender)
    return {"result": result}


class Review(BaseModel):
    approve: bool
    reason: str = ""


@app.post("/api/{h}/review/{tid}")
def review(h: int, tid: int, f: Review, authorization: str = Header()):
    with d.engine.begin() as c:
        lock(c, h)
        u, _ = access(c, authorization, h)
        t = d.one(c, d.tasks, id=tid)
        require(t and t.status == "PENDING", "Task no longer open", 409)
        a = d.one(c, d.actions, id=t.action)
        m = d.one(c, d.messages, id=a.message)
        require(m.hotel == h)
        state = "APPROVED" if f.approve else "REJECTED"
        d.update(c, d.tasks, tid, status=state, reviewer=u.sender, reason=f.reason)
        if f.approve:
            e = Event.model_validate(a.payload)
            reason, snap = validate(c, m, e)
            require(not reason and snap == t.snapshot, "Evidence changed", 409)
            apply(c, m, e, snap)
        d.update(c, d.actions, a.id, decision=state)
        d.log(c, h, u.sender, state, task=tid, reason=f.reason)
    return {"status": state}


class Incoming(BaseModel):
    hotel_id: str
    external_message_id: str = Field(min_length=1, max_length=128)
    sender_external_id: str
    message: str = Field(min_length=1, max_length=6000)
    occurred_at: AwareDatetime
    source: str = "POSTMAN"


def run(mid):
    try:
        with d.engine.connect() as c:
            m = d.one(c, d.messages, id=mid)
            context = {
                "rooms": list(board(c, m.hotel)),
                "open_issues": [
                    i["ref"]
                    for i in d.rows(c, d.issues, hotel=m.hotel)
                    if i["state"] != "RESOLVED"
                ],
            }
        extraction = provider.extract(m.body, context)
        with d.engine.begin() as c:
            lock(c, m.hotel)
            if d.one(c, d.messages, id=mid).state != "PENDING":
                return
            process(c, m, extraction)
            d.update(c, d.messages, mid, state="PROCESSED")
    except Exception as exc:
        logging.warning("Message %s extraction failed (%s)", mid, type(exc).__name__)
        with d.engine.begin() as c:
            c.execute(
                d.messages.update()
                .where(d.messages.c.id == mid, d.messages.c.state == "PENDING")
                .values(state="FAILED")
            )


def receive(c, h, f, bg):
    at = f.occurred_at.astimezone(UTC).isoformat()
    fp = d.fingerprint(h, f.sender_external_id, at, f.message)
    old = d.one(c, d.messages, fingerprint=fp) or d.one(
        c, d.messages, hotel=h, external=f.external_message_id, source=f.source
    )
    if old:
        return {"id": old.id, "duplicate": True}
    mid = d.add(
        c,
        d.messages,
        hotel=h,
        sender=f.sender_external_id,
        at=at,
        body=f.message,
        source=f.source,
        external=f.external_message_id,
        fingerprint=fp,
        state="PENDING",
        received=d.now(),
    )
    bg.add_task(hosted.wake.set) if d.hosted else bg.add_task(run, mid)
    return {"id": mid, "duplicate": False}


@app.post("/api/webhooks/site-messages", status_code=202)
def hook(f: Incoming, bg: BackgroundTasks, x_webhook_secret: str = Header()):
    secret = os.getenv("WEBHOOK_SECRET")
    require(secret and compare_digest(secret, x_webhook_secret))
    f.sender_external_id = d.resolve_sender(f.sender_external_id)
    hotel = None
    with d.engine.connect() as c:
        hotel = d.one(c, d.hotels, code=f.hotel_id)
    require(hotel, "Unknown hotel", 404)
    with d.engine.begin() as c:
        lock(c, hotel.id)
        return receive(c, hotel.id, f, bg)


class Paste(BaseModel):
    text: str = Field(max_length=30000)


@app.post("/api/{h}/import")
def paste(h: int, p: Paste, bg: BackgroundTasks, authorization: str = Header()):
    with d.engine.begin() as c:
        lock(c, h)
        access(c, authorization, h)
        result = []
        for line in p.text.splitlines():
            if not line.strip() or line.startswith("Opening team |"):
                continue
            try:
                time, name, body = line.split(" | ", 2)
                sender = name.split(" (")[0].strip()
                u = d.one(c, d.users, name=sender)
                f = Incoming(
                    hotel_id=str(h),
                    source="IMPORT",
                    external_message_id=token_hex(8),
                    sender_external_id=u.sender if u else "unknown:" + sender,
                    message=body,
                    occurred_at=d.ist("2027-02-09 " + time),
                )
            except ValueError:
                raise HTTPException(422, "Expected HH:MM | Name (role) | Message")
            result.append(receive(c, h, f, bg))
        require(result, "No messages", 422)
        return result


@app.post("/api/{h}/retry/{mid}")
def retry(h: int, mid: int, bg: BackgroundTasks, authorization: str = Header()):
    with d.engine.begin() as c:
        lock(c, h)
        access(c, authorization, h)
        m = d.one(c, d.messages, id=mid)
        require(m and m.hotel == h and m.state in ("PENDING", "FAILED"))
        d.update(c, d.messages, mid, state="PENDING")
        bg.add_task(hosted.wake.set) if d.hosted else bg.add_task(run, mid)
    return {"id": mid}


class ManagerDecision(BaseModel):
    action: Literal["BLOCK", "RELEASE"]
    reason: str = Field(min_length=1, max_length=500)
    version: int
    acknowledge: bool = False


@app.post("/api/{h}/rooms/{rid}/override")
def override(h: int, rid: int, f: ManagerDecision, authorization: str = Header()):
    with d.engine.begin() as c:
        lock(c, h)
        user, _ = access(c, authorization, h)
        r = next((x for x in board(c, h).values() if x["id"] == rid), None)
        require(
            r and r["version"] == f.version,
            "Room changed. Reopen it to review the latest evidence.",
            409,
        )
        require(r["status"] not in ("BOOKED", "EXCLUDED"), "Room outside handover", 409)
        require(f.reason.strip(), "Enter a reason", 422)
        if f.action == "RELEASE":
            require(r["status"] == "BLOCKED", "Room is not blocked", 409)
            require(
                r["evaluated_status"] == "AVAILABLE" or f.acknowledge,
                "Acknowledge unmet checks",
                422,
            )
        else:
            require(r["override"] != "BLOCK", "Already held", 409)
        d.log(
            c,
            h,
            user.sender,
            "Room override",
            handover=rid,
            room=r["number"],
            action=f.action,
            reason=f.reason.strip(),
            previous=r["status"],
            evaluated=r["evaluated_status"],
            evidence=r["reasons"],
            version=f.version + 1,
            acknowledged=f.acknowledge,
        )
        refresh(c, h, [rid], user.sender)
        return {"status": d.one(c, d.hand, id=rid).status}


class SiteUpdate(BaseModel, extra="forbid"):
    message: str = Field(min_length=1, max_length=6000)
    request_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{8,64}$")


@app.post("/api/{h}/site-chat", status_code=202)
def site_chat(
    h: int, f: SiteUpdate, bg: BackgroundTasks, authorization: str = Header()
):
    require(f.message.strip(), "Enter a message", 422)
    with d.engine.begin() as c:
        lock(c, h)
        user, _ = access(c, authorization, h, ["QA", "KIT"])
        # Advance the fictional case clock beyond both chat and checklist evidence.
        latest = [d.ist("2027-02-09 15:45")]
        latest.extend(m["at"] for m in d.rows(c, d.messages, hotel=h))
        for room in board(c, h).values():
            latest.extend(x["at"] for x in room["history"] + room["issues"])
        at = datetime.fromisoformat(max(latest)) + timedelta(minutes=1)
        incoming = Incoming(
            hotel_id=str(h),
            external_message_id=f"{user.id}-{f.request_id}",
            sender_external_id=user.sender,
            source="SITE_UI",
            message=f.message.strip(),
            occurred_at=at,
        )
        return receive(c, h, incoming, bg)


@app.get("/api/{h}/issues")
def issue_list(h: int, authorization: str = Header()):
    with d.engine.connect() as c:
        access(c, authorization, h)
        staff = roster(c, h)
        names = {u.sender: u.name for u in staff}
        people = {
            u.user_id: u.name
            for u in staff
            if u.role in ("MANAGER", "QA", "KIT", "INSTALLER")
        }
        q = (
            select(d.issues, d.rooms.c.number, d.links.c.association, d.links.c.ended)
            .select_from(
                d.issues.outerjoin(d.links, d.links.c.issue == d.issues.c.id)
                .outerjoin(d.hand, d.hand.c.id == d.links.c.handover)
                .outerjoin(d.rooms, d.rooms.c.id == d.hand.c.room)
            )
            .where(d.issues.c.hotel == h)
            .order_by(d.rooms.c.number)
        )
        msgs = {m["id"]: m for m in d.rows(c, d.messages, hotel=h)}
        grouped = {}
        for row in c.execute(q).mappings():
            msg = msgs.get(row.message)
            issue = grouped.setdefault(
                row.id,
                dict(
                    id=row.id,
                    ref=row.ref,
                    severity=row.severity,
                    state=row.state,
                    description=row.description,
                    reporter=names.get(row.actor, row.actor),
                    source="Site chat" if msg else "Room checklist",
                    reported=msg["at"]
                    if msg
                    else (row.at if row.state != "RESOLVED" else None),
                    resolved=row.at if row.state == "RESOLVED" else None,
                    evidence=msg["body"] if msg else None,
                    rooms=[],
                    possible=False,
                    events=[],
                    assignee=None,
                    revision=0,
                ),
            )
            if row.number and not row.ended:
                issue["rooms"].append(row.number)
                issue["possible"] |= row.association == "POSSIBLE"
        for entry in sorted(d.rows(c, d.audit, hotel=h), key=lambda x: x["id"]):
            details = entry["details"]
            item = grouped.get(details.get("issue"))
            if not item and details.get("ref"):
                item = next(
                    (x for x in grouped.values() if x["ref"] == details["ref"]), None
                )
            if not item:
                continue
            if entry["event"] == "Assigned":
                item["assignee"] = details["to"]
                item["revision"] = entry["id"]
            msg = msgs.get(details.get("message"))
            item["events"].append(
                dict(
                    event=entry["event"],
                    actor=names.get(entry["actor"], entry["actor"]),
                    at=msg["at"] if msg else entry["at"],
                    note=details.get("note") or (msg["body"] if msg else ""),
                )
            )
            if entry["event"] == "Issue reported":
                item["reported"] = details.get(
                    "reported", item["reported"] or entry["at"]
                )
        return {"issues": list(grouped.values()), "people": people}


class Assignment(BaseModel):
    user_id: int | None
    revision: int


@app.post("/api/{h}/issues/{key}/assign")
def assign_issue(h: int, key: int, f: Assignment, authorization: str = Header()):
    with d.engine.begin() as c:
        lock(c, h)
        user, _ = access(c, authorization, h)
        issue = d.one(c, d.issues, id=key, hotel=h)
        require(issue and issue.state != "RESOLVED", "Issue is closed or missing", 409)
        latest = max(
            (
                x["id"]
                for x in d.rows(c, d.audit, hotel=h, event="Assigned")
                if x["details"]["issue"] == key
            ),
            default=0,
        )
        require(f.revision == latest, "Assignment changed. Refresh and try again.", 409)
        target = next(
            (
                u
                for u in roster(c, h)
                if u.user_id == f.user_id
                and u.role in ("QA", "KIT", "INSTALLER", "MANAGER")
            ),
            None,
        )
        require(f.user_id is None or target, "Choose a hotel team member", 422)
        d.log(
            c,
            h,
            user.sender,
            "Assigned",
            issue=key,
            to=f.user_id,
            note=target.name if target else "Unassigned",
        )
    return {"ok": True}
