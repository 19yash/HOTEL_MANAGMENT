import re
import os

from db import (
    audit,
    members,
    users,
    actions,
    add,
    checks,
    hand,
    issues,
    links,
    log,
    one,
    role,
    rooms,
    rows,
    tasks,
    update,
)

from sop import SOP as SOP
from provider import Event

AUTH = {
    "BLOCK": "QA",
    "KIT_FAILED": "KIT",
    "QA_PASS": "QA",
    "KIT_PASS": "KIT",
    "RELEASE": "QA",
    "IDENTIFY": "QA",
    "COSMETIC": "QA",
}


def evaluate(scope, booked, qa, kit, blockers):
    if scope != "tonight":
        return "EXCLUDED"
    if booked:
        return "BOOKED"
    if blockers or "FAILED" in (qa, kit):
        return "BLOCKED"
    return "AVAILABLE" if qa == kit == "PASSED" else "PENDING_INSPECTION"


def roster(c, h):
    return (
        c.execute(
            users.join(members, users.c.id == members.c.user_id)
            .select()
            .where(members.c.hotel == h)
        )
        .mappings()
        .all()
    )


def board(c, h, staff=None):
    staff = roster(c, h) if staff is None else staff
    names = {u.sender: u.name for u in staff}

    def owner(role):
        return (
            ", ".join(dict.fromkeys(u.name for u in staff if u.role == role))
            or {
                "QA": "QA inspector",
                "KIT": "Kit manager",
                "MANAGER": "Operations manager",
            }[role]
        )

    result = {}
    if c.dialect.name == "postgresql":
        # One snapshot avoids per-room round trips to hosted Postgres.
        data = c.exec_driver_sql(
            """
        WITH r AS (SELECT * FROM lyor_demo.rooms WHERE hotel=%s),
        h AS (SELECT * FROM lyor_demo.room_handovers WHERE room IN (SELECT id FROM r))
        SELECT (SELECT jsonb_agg(r) FROM r),(SELECT jsonb_agg(h) FROM h),
        (SELECT jsonb_agg(x) FROM lyor_demo.checklists x WHERE handover IN (SELECT id FROM h)),
        (SELECT jsonb_agg(x) FROM lyor_demo.issue_handovers x WHERE ended IS NULL AND handover IN (SELECT id FROM h)),
        (SELECT jsonb_agg(x) FROM lyor_demo.issues x WHERE hotel=%s)
        """,
            (h, h),
        ).one()
        hotel_rooms, cycles, history_rows, associations, issue_rows = [
            x or [] for x in data
        ]
    else:
        hotel_rooms = rows(c, rooms, hotel=h)
        cycles = rows(c, hand)
        history_rows = rows(c, checks)
        associations = rows(c, links, ended=None)
        issue_rows = rows(c, issues, hotel=h)
    decisions = sorted(
        rows(c, audit, hotel=h, event="Room override"),
        key=lambda x: x["id"],
        reverse=True,
    )
    indexed = {i["id"]: i for i in issue_rows}
    for room in sorted(hotel_rooms, key=lambda x: x["number"]):
        r = max(
            (cycle for cycle in cycles if cycle["room"] == room["id"]),
            key=lambda x: x["cycle"],
        )
        history = sorted(
            (x for x in history_rows if x["handover"] == r["id"]),
            key=lambda x: x["at"],
            reverse=True,
        )
        active = [
            dict(indexed[l["issue"]], association=l["association"])
            for l in associations
            if l["handover"] == r["id"]
        ]
        blockers = [
            i
            for i in active
            if i["severity"] == "BLOCKING" and i["state"] != "RESOLVED"
        ]
        reasons = []
        responsible = []
        for x in history:
            x["actor"] = names.get(x["actor"], x["actor"])
        for kind in ("QA", "KIT"):
            records = [x for x in history if x["kind"] == kind]
            latest = [x for x in records if x["at"] == records[0]["at"]]
            r[kind] = (
                "FAILED"
                if any(x["result"] == "FAILED" for x in latest)
                else "PASSED"
                if latest
                else "PENDING"
            )
            if r[kind] != "PASSED":
                note = latest[0]["note"] if latest else ""
                responsible.append(owner(kind))
                action = (
                    "Complete the QA inspection"
                    if kind == "QA"
                    else "Confirm receipt of the full kit"
                )
                reasons.append(action + (" · " + note if note else ""))
        for i in blockers:
            responsible.append(owner("QA"))
            ref = i["ref"]
            if i["association"] == "POSSIBLE":
                reasons.append(f"Identify which room is affected by {ref}.")
            else:
                reasons.append(f"Check the repair and close {ref} if fixed.")
        r["status"] = evaluate(
            r["scope"], r["status"] == "BOOKED", r["QA"], r["KIT"], blockers
        )
        r["evaluated_status"] = r["status"]
        r["decisions"] = [
            dict(x["details"], actor=x["actor"], at=x["at"])
            for x in decisions
            if x["details"]["handover"] == r["id"]
        ]
        r["override"] = None
        if r["decisions"] and r["status"] not in ("BOOKED", "EXCLUDED"):
            last = r["decisions"][0]
            if last["action"] == "BLOCK":
                r["override"] = "BLOCK"
                r["status"] = "BLOCKED"
                responsible.insert(0, owner("MANAGER"))
                reasons.insert(0, "Manager hold · " + last["reason"])
            elif last["version"] == r["version"] and r["status"] != "AVAILABLE":
                r["override"] = "RELEASE"
                r["status"] = "AVAILABLE"
                reasons.insert(0, "Manager release · " + last["reason"])
        result[room["number"]] = dict(
            r,
            number=room["number"],
            floor=room["floor"],
            history=history,
            issues=active,
            reasons=reasons,
            owners=list(dict.fromkeys(responsible)),
        )
    return result


def refresh(c, h, ids, actor, source=None):
    c.execute(
        hand.update().where(hand.c.id.in_(ids)).values(version=hand.c.version + 1)
    )
    for r in board(c, h).values():
        if r["id"] in ids:
            old = one(c, hand, id=r["id"])
            update(c, hand, r["id"], status=r["status"])
            log(
                c,
                h,
                actor,
                "Evaluated",
                room=r["number"],
                previous=old.status,
                current=r["status"],
            )
    for task in rows(c, tasks, status="PENDING"):
        if any(x["id"] in ids for x in task["snapshot"].values()):
            action = one(c, actions, id=task["action"])
            # Independent facts quoted from one message may be reviewed in either order.
            if source is not None and action.message == source.id:
                reason, snapshot = validate(
                    c, source, Event.model_validate(action.payload)
                )
                if not reason and snapshot.keys() == task["snapshot"].keys():
                    update(c, tasks, task["id"], snapshot=snapshot)
                    continue
            update(c, tasks, task["id"], status="SUPERSEDED")
            update(c, actions, action.id, decision="Superseded")


def defect(c, h, ids, actor, desc, severity, ref, at, mid=None):
    key = add(
        c,
        issues,
        hotel=h,
        ref=ref,
        description=desc,
        severity=severity,
        state="OPEN",
        actor=actor,
        at=at,
        message=mid,
    )
    for rid in ids:
        add(
            c,
            links,
            issue=key,
            handover=rid,
            association="POSSIBLE" if len(ids) > 1 else "CONFIRMED",
        )
    return key


def validate(c, m, e):
    h = m.hotel
    if e.kind == "INFO":
        return "Information only", {}
    if role(c, h, m.sender) != AUTH[e.kind]:
        return "Unauthorized sender", {}
    if e.quote not in m.body or "forwarding" in m.body.lower():
        return "Unverified evidence", {}
    if e.kind == "QA_PASS" and not (
        re.search(r"\b(?:QA|inspection|quality check)\b", e.quote, re.I)
        and re.search(r"\bpass(?:ed|es)?\b", e.quote, re.I)
        and not re.search(r"\b(?:not|failed|never|didn.t)\b", e.quote, re.I)
    ):
        return "No explicit QA pass", {}
    b = board(c, h)
    nums = set(e.rooms)
    issue = one(c, issues, hotel=h, ref=e.ref) if e.ref else None
    if e.kind in ("RELEASE", "IDENTIFY"):
        if (
            not issue
            or issue.state == "RESOLVED"
            or issue.at >= m.at
            or e.ref not in m.body
        ):
            return "Check issue reference or time", {}
        affected = {
            n for n, r in b.items() if any(i["id"] == issue.id for i in r["issues"])
        }
        if e.kind == "IDENTIFY" and (
            len(nums) != 1
            or len(affected) < 2
            or not nums <= affected
            or not all(n in m.body for n in nums)
        ):
            return "Check identification", {}
        if e.kind == "RELEASE" and (len(affected) != 1 or (nums and nums != affected)):
            return "Clarify affected room", {}
        nums = affected
    else:
        if issue and e.kind in ("BLOCK", "COSMETIC"):
            return "Existing issue · review", {}
        if any(n not in m.body for n in nums):
            return "Unverified room", {}
    if not nums or not nums <= b.keys():
        return "Unknown room", {}
    if e.kind in ("KIT_PASS", "QA_PASS", "KIT_FAILED"):
        for n in nums:
            if any(
                x["kind"] == e.kind.split("_")[0] and x["at"] >= m.at
                for x in b[n]["history"]
            ):
                return "Stale or conflicting check", {}
    return "", {n: {"id": b[n]["id"], "version": b[n]["version"]} for n in sorted(nums)}


def apply(c, m, e, snap):
    ids = [x["id"] for x in snap.values()]
    if e.kind in ("BLOCK", "COSMETIC"):
        defect(
            c,
            m.hotel,
            ids,
            m.sender,
            e.quote,
            "BLOCKING" if e.kind == "BLOCK" else "COSMETIC",
            e.ref or f"M{m.id}-{ids[0]}-{len(rows(c, issues))}",
            m.at,
            m.id,
        )
    elif e.kind in ("RELEASE", "IDENTIFY"):
        i = one(c, issues, hotel=m.hotel, ref=e.ref)
        log(
            c,
            m.hotel,
            m.sender,
            "Release" if e.kind == "RELEASE" else "Room identified",
            issue=i.id,
            message=m.id,
        )
        if e.kind == "RELEASE":
            update(c, issues, i.id, state="RESOLVED", at=m.at)
        else:
            for l in rows(c, links, issue=i.id, ended=None):
                update(c, links, l["id"], ended=m.at)
            add(
                c,
                links,
                issue=i.id,
                handover=snap[e.rooms[0]]["id"],
                association="CONFIRMED",
            )
            update(c, issues, i.id, at=m.at)
    else:
        for rid in ids:
            add(
                c,
                checks,
                handover=rid,
                kind=e.kind.split("_")[0],
                result="FAILED" if e.kind == "KIT_FAILED" else "PASSED",
                actor=m.sender,
                at=m.at,
                message=m.id,
                note=e.quote,
                items={},
            )
    if e.kind != "COSMETIC":
        refresh(c, m.hotel, ids, m.sender, source=m)


def process(c, m, extraction):
    for e in sorted(
        extraction.events,
        key=lambda e: e.kind not in ("BLOCK", "KIT_FAILED", "COSMETIC"),
    ):
        # Preserve an unambiguous code even when omitted from the quoted sentence.
        if (
            e.kind in ("BLOCK", "COSMETIC", "RELEASE", "IDENTIFY")
            and len(extraction.events) == 1
        ):
            refs = set(re.findall(r"\b[A-Z]{1,6}\d{1,8}\b", m.body))
            if len(refs) == 1 and not e.ref:
                e = e.model_copy(update={"ref": next(iter(refs))})
        reason, snap = validate(c, m, e)
        auto = e.kind in ("BLOCK", "KIT_FAILED", "COSMETIC")
        aid = add(
            c,
            actions,
            message=m.id,
            payload=e.model_dump(),
            model=os.getenv("AI_MODEL"),
            decision=reason or ("Applied" if auto else "Review required"),
        )
        if reason:
            continue
        if auto:
            apply(c, m, e, snap)
        else:
            add(c, tasks, action=aid, snapshot=snap, status="PENDING")
