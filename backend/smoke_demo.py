"""Manual live checks on the fictional opening project. Uses the local demo only."""

import os, time
import httpx
from dotenv import load_dotenv

load_dotenv()
base = "http://127.0.0.1:8134/api/"
headers = {"Authorization": "Demo manager_001"}


def dashboard():
    r = httpx.get(base + "1/dashboard", headers=headers, timeout=45)
    r.raise_for_status()
    return r.json()


def send(i, sender, msg):
    body = dict(
        hotel_id="hotel_001",
        external_message_id="lyor-verify-" + str(i),
        sender_external_id=sender,
        message=msg,
        occurred_at=f"2027-02-09T15:5{i}:00+05:30",
    )

    def submit():
        r = httpx.post(
            base + "webhooks/site-messages",
            headers={"X-Webhook-Secret": os.environ["WEBHOOK_SECRET"]},
            json=body,
            timeout=45,
        )
        r.raise_for_status()
        return r.json()

    mid = submit()["id"]
    print("Received", mid, flush=True)
    if i == 1:
        assert submit()["duplicate"]
    for _ in range(18):
        time.sleep(2)
        d = dashboard()
        item = next(x for x in d["messages"] if x["id"] == mid)
        if item["state"] == "FAILED":
            raise RuntimeError("extraction failed")
        if item["state"] == "PROCESSED":
            a = next(x for x in d["actions"] if x["message"] == mid)
            print(a["payload"]["kind"], a["decision"], flush=True)
            return d, mid
    raise RuntimeError("timeout")


def ready(d):
    return [r["number"] for r in d["rooms"] if r["status"] == "AVAILABLE"]


if __name__ == "__main__":
    print("Baseline", ready(dashboard()), flush=True)
    qa = os.environ["QA_SENDER_ID"]
    d, mid = send(
        1,
        qa,
        "QA verification V305: Room 305 door lock has failed. Blocking guest handover.",
    )
    assert "305" not in ready(d)
    d, mid = send(2, "ajay_001", "I release QA defect V305 for room 305.")
    assert not any(t["event"]["message"] == mid for t in d["tasks"])
    d, mid = send(
        4,
        qa,
        "V305: I explicitly release defect V305 for room 305 after verifying the repaired door lock.",
    )
    task = next(t for t in d["tasks"] if t["event"]["message"] == mid)
    assert (
        task["event"]["payload"]["kind"] == "RELEASE"
        and task["event"]["payload"]["ref"] == "V305"
    )
    r = httpx.post(
        base + "1/review/" + str(task["id"]),
        headers=headers,
        json={"approve": True, "reason": "Synthetic demo verification"},
        timeout=50,
    )
    r.raise_for_status()
    print("After approval", ready(dashboard()))
