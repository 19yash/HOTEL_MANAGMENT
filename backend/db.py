from sop import sample_items
import csv
import os
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from sqlalchemy import (
    JSON,
    ForeignKey,
    MetaData,
    Table,
    UniqueConstraint,
    create_engine,
    select,
)
from sqlalchemy import Column as C
from sqlalchemy import Integer as I
from sqlalchemy import String as S
from sqlalchemy.dialects.postgresql import JSONB

ROOT = Path(__file__).resolve().parent
hosted = bool(os.getenv("K_SERVICE")) or os.getenv("LYOR_HOSTED") == "true"
if not hosted:
    load_dotenv(ROOT / ".env")
url = os.getenv("DATABASE_URL", "sqlite:///lyor.db").replace(
    "postgresql://", "postgresql+psycopg://", 1
)
engine = create_engine(
    url,
    pool_pre_ping=True,
    hide_parameters=True,
    connect_args={"sslmode": "require", "connect_timeout": 10}
    if url.startswith("postgresql")
    else {},
    **(
        {"pool_size": 4, "max_overflow": 2, "pool_timeout": 15, "pool_recycle": 900}
        if hosted
        else {}
    ),
)
if engine.dialect.name == "postgresql":
    engine = engine.execution_options(schema_translate_map={None: "lyor_demo"})


def initialize():
    with engine.begin() as c:
        if c.dialect.name == "postgresql":
            c.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS lyor_demo")
            c.exec_driver_sql(
                "REVOKE ALL ON SCHEMA lyor_demo FROM PUBLIC, anon, authenticated"
            )
        meta.create_all(c)
        seed(c)


def resolve_sender(sender):
    aliases = {
        os.environ[r + "_SENDER_ID"]: canonical
        for r, canonical in [
            ("QA", "dev_001"),
            ("KIT", "meera_001"),
            ("MANAGER", "manager_001"),
        ]
        if os.getenv(r + "_SENDER_ID")
    }
    if len(aliases) != sum(
        bool(os.getenv(r + "_SENDER_ID")) for r in ["QA", "KIT", "MANAGER"]
    ):
        raise ValueError("Duplicate sender IDs")
    if sender in aliases:
        return aliases[sender]
    return "unknown:" + sender if sender in aliases.values() else sender


meta = MetaData()
J = JSON().with_variant(JSONB, "postgresql")


def table(name, *cols):
    return Table(name, meta, C("id", I, primary_key=True), *cols)


def fk(name, target, optional=False):
    return C(name, I, ForeignKey(target + ".id"), nullable=optional, index=True)


hotels = table("hotels", C("code", S, unique=True), C("name", S))
users = table(
    "users", C("name", S), C("sender", S, unique=True), C("auth_id", S, unique=True)
)
members = table(
    "hotel_users",
    fk("hotel", "hotels"),
    fk("user_id", "users"),
    C("role", S),
    UniqueConstraint("hotel", "user_id"),
)
rooms = table(
    "rooms",
    fk("hotel", "hotels"),
    C("number", S),
    C("floor", I),
    C("details", J),
    UniqueConstraint("hotel", "number"),
)
hand = table(
    "room_handovers",
    fk("room", "rooms"),
    C("cycle", I, default=1),
    C("scope", S),
    C("status", S, default="PENDING_INSPECTION"),
    C("version", I, default=0),
    UniqueConstraint("room", "cycle"),
)
messages = table(
    "site_messages",
    fk("hotel", "hotels"),
    C("external", S),
    C("fingerprint", S, unique=True),
    C("sender", S),
    C("body", S),
    C("at", S),
    C("state", S),
    C("source", S),
    C("received", S),
    UniqueConstraint("hotel", "source", "external"),
)
checks = table(
    "checklists",
    fk("handover", "room_handovers"),
    C("kind", S),
    C("result", S),
    C("items", J),
    C("actor", S),
    C("at", S),
    C("ref", S),
    C("note", S),
    fk("message", "site_messages", True),
)
issues = table(
    "issues",
    fk("hotel", "hotels"),
    C("ref", S),
    C("description", S),
    C("severity", S),
    C("state", S),
    C("at", S),
    C("actor", S),
    fk("message", "site_messages", True),
    UniqueConstraint("hotel", "ref"),
)
links = table(
    "issue_handovers",
    fk("issue", "issues"),
    fk("handover", "room_handovers"),
    C("association", S),
    C("ended", S),
)
actions = table(
    "ai_actions",
    fk("message", "site_messages"),
    C("payload", J),
    C("decision", S),
    C("model", S),
)
tasks = table(
    "tasks",
    fk("action", "ai_actions"),
    C("snapshot", J),
    C("status", S),
    C("reviewer", S),
    C("reason", S),
)
audit = table(
    "audit_logs",
    fk("hotel", "hotels"),
    C("actor", S),
    C("event", S),
    C("details", J),
    C("at", S),
)


def now():
    return datetime.now(UTC).isoformat()


def ist(value):
    return (
        datetime.fromisoformat(value)
        .replace(tzinfo=ZoneInfo("Asia/Kolkata"))
        .astimezone(UTC)
        .isoformat()
    )


def add(c, t, **kw):
    return c.execute(t.insert().values(**kw)).inserted_primary_key[0]


def rows(c, t, **kw):
    return [dict(x) for x in c.execute(select(t).filter_by(**kw)).mappings()]


def one(c, t, **kw):
    return c.execute(select(t).filter_by(**kw)).mappings().one_or_none()


def update(c, t, key, **kw):
    c.execute(t.update().where(t.c.id == key).values(**kw))


def log(c, h, actor, event, **details):
    add(c, audit, hotel=h, actor=actor, event=event, details=details, at=now())


def role(c, h, sender):
    u = one(c, users, sender=sender)
    m = u and one(c, members, hotel=h, user_id=u.id)
    return m.role if m else "UNKNOWN"


def fingerprint(h, s, at, body):
    from hashlib import sha256

    return sha256(repr((h, s, at, " ".join(body.split()))).encode()).hexdigest()


def seed(c):
    if rows(c, hotels):
        return
    h = add(c, hotels, code="hotel_001", name="Hotel Opening Project")
    for name, r in [
        ("Manager", "MANAGER"),
        ("Dev", "QA"),
        ("Meera", "KIT"),
        ("Ajay", "INSTALLER"),
        ("Tara", "WAREHOUSE"),
        ("Rohan", "SUPERVISOR"),
    ]:
        u = add(
            c,
            users,
            name=name,
            sender=name.lower() + "_001",
            auth_id=os.getenv(r + "_UUID") or None,
        )
        add(c, members, hotel=h, user_id=u, role=r)
    data = ROOT.parent / "data"

    def csvrows(f):
        with (data / (f + ".csv")).open() as file:
            return list(csv.reader(file))[1:]

    ids = {}
    for n, f, scope in csvrows("Room_register"):
        room = add(c, rooms, hotel=h, number=n, floor=int(f), details={})
        ids[n] = add(c, hand, room=room, scope=scope)
    for ref, n, at, result in csvrows("Inspection_export"):
        add(
            c,
            checks,
            handover=ids[n],
            kind="QA",
            actor="QA export",
            at=ist(at),
            ref=ref,
            result="PASSED" if result == "PASS" else "FAILED",
            items=sample_items("QA", ref),
        )
    for ref, n, actor, at, result, note in csvrows("Kit_receipts"):
        add(
            c,
            checks,
            handover=ids[n],
            kind="KIT",
            actor=actor,
            at=ist(at),
            ref=ref,
            result="PASSED" if result == "COMPLETE" else "FAILED",
            items=sample_items("KIT", ref),
            note=note,
        )
    baseline = {"B42": ["302"], "C18": ["303"], "G19": ["306", "307"]}
    for line in (data / "Site_chat_1545.txt").read_text().splitlines()[1:]:
        time, name, body = line.split(" | ", 2)
        at = ist("2027-02-09 " + time)
        sender = name.split()[0].lower() + "_001"
        mid = add(
            c,
            messages,
            hotel=h,
            external=time,
            source="IMPORT",
            sender=sender,
            body=body,
            at=at,
            received=now(),
            state="IMPORTED",
            fingerprint=fingerprint(h, sender, at, body),
        )
        ref = body.split(":")[0]
        if ref in baseline:
            issue = add(
                c,
                issues,
                hotel=h,
                ref=ref,
                actor="Dev",
                description=body,
                severity="COSMETIC" if ref == "C18" else "BLOCKING",
                state="OPEN",
                at=at,
                message=mid,
            )
            for n in baseline[ref]:
                add(
                    c,
                    links,
                    issue=issue,
                    handover=ids[n],
                    association="POSSIBLE" if ref == "G19" else "CONFIRMED",
                )
        if sender == "ajay_001" and "302" in body:
            update(
                c,
                issues,
                one(c, issues, hotel=h, ref="B42").id,
                state="REPAIR_REPORTED",
            )
            log(c, h, "Ajay", "Repair reported", message=mid, ref="B42")
