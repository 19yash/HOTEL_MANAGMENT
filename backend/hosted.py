"""Cloud Run configuration and recovery for the persisted site-message queue."""

import logging
import os
import re
from threading import Event, Thread
from uuid import UUID
from sqlalchemy import select, text

import db as d


def role_map():
    mapping = {}
    for role, sender in [
        ("MANAGER", "manager_001"),
        ("QA", "dev_001"),
        ("KIT", "meera_001"),
    ]:
        try:
            uid = str(UUID(os.environ[role + "_UUID"]))
        except (KeyError, ValueError):
            raise RuntimeError(
                "Set " + role + "_UUID to the Supabase Auth user UUID"
            ) from None
        mapping[uid] = sender
    if len(mapping) != 3:
        raise RuntimeError("Use three distinct Auth UUIDs")
    return mapping


def validate():
    if (
        os.getenv("LOCAL_DEMO", "false").lower() != "false"
        or d.engine.dialect.name != "postgresql"
    ):
        raise RuntimeError("Cloud Run requires PostgreSQL and LOCAL_DEMO=false")
    if not re.fullmatch(
        r"https://[a-z0-9-]+[.]supabase[.]co", os.getenv("SUPABASE_URL", "")
    ) or not os.getenv("SUPABASE_ANON_KEY", "").startswith("sb_publishable_"):
        raise RuntimeError("Check Supabase project URL and publishable key")
    for key in (
        "WEBHOOK_SECRET",
        "AI_MODEL",
        "GEMINI_API_KEY",
        "QA_SENDER_ID",
        "KIT_SENDER_ID",
        "MANAGER_SENDER_ID",
    ):
        if not os.getenv(key):
            raise RuntimeError("Missing " + key)
    d.resolve_sender("")
    with d.engine.connect() as c:
        for uid, sender in role_map().items():
            u = d.one(c, d.users, sender=sender)
            if not u or u.auth_id not in (uid, None, ""):
                raise RuntimeError(
                    "Missing user or conflicting auth mapping for " + sender
                )
        c.execute(select(d.hand.c.id).limit(1))


wake = Event()


def start_worker(process):
    """Serialize claimed work with a PostgreSQL transaction lock across instances.
    Crashes release the lock and leave an uncommitted message PENDING.
    """
    stop = Event()

    def worker():
        while not stop.is_set():
            wake.clear()
            try:
                with d.engine.begin() as c:
                    if c.scalar(text("SELECT pg_try_advisory_xact_lock(748932101)")):
                        mid = c.scalar(
                            select(d.messages.c.id)
                            .where(d.messages.c.state == "PENDING")
                            .order_by(d.messages.c.id)
                            .limit(1)
                        )
                        if mid is not None:
                            process(mid)
                            continue
            except Exception as exc:
                logging.error("Message worker unavailable (%s)", type(exc).__name__)
            wake.wait(30)

    thread = Thread(target=worker, name="site-chat", daemon=True)
    thread.start()

    def shutdown():
        stop.set()
        wake.set()
        thread.join(timeout=2)

    return shutdown
