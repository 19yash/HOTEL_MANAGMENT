"""Populate empty imported answers for the supplied demo only. Safe to repeat."""

import csv
import db as d
from sop import sample_items


def populate(c):
    hotel = d.one(c, d.hotels, code="hotel_001")
    records = {}
    for kind, file in [("QA", "Inspection_export"), ("KIT", "Kit_receipts")]:
        with (d.ROOT.parent / "data" / (file + ".csv")).open() as f:
            for ref, number, *_ in list(csv.reader(f))[1:]:
                records[kind, ref] = number
    rooms = {r["id"]: r["number"] for r in d.rows(c, d.rooms, hotel=hotel.id)}
    ids = {
        r["id"]: rooms[r["room"]]
        for r in d.rows(c, d.hand, cycle=1)
        if r["room"] in rooms
    }
    changed = 0
    for x in d.rows(c, d.checks, message=None):
        if (
            x["handover"] not in ids
            or records.get((x["kind"], x["ref"])) != ids[x["handover"]]
            or x["items"]
        ):
            continue
        d.update(c, d.checks, x["id"], items=sample_items(x["kind"], x["ref"]))
        changed += 1
    return changed


if __name__ == "__main__":
    with d.engine.begin() as c:
        print("Sample records updated", populate(c))
        assert populate(c) == 0
        print("Repeat run made no changes")
