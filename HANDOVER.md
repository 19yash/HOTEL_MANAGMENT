# Lyor hotel handover

## Try the demo

Open [Lyor on Cloud Run](https://lyor-web-623o4d7afq-el.a.run.app). Sign in with the operations manager email and password supplied separately by the project owner. Select **Practice Hotel** for test changes. QA and kit use separate accounts. The public page and auth configuration were verified. Hosted password login was not independently tested.

For a password-free walkthrough, follow [local setup](README.md) with the included SQLite defaults. Select Operations manager, Dev (QA inspector) or Meera (Kit manager). Sign out to switch roles. Checklists work without an AI key. Chat extraction requires provider configuration in the README.

## From site chat to the client list

1. Site chat or the authenticated webhook submits a message. The API stores the original, checks for duplicates and maps the sender ID to a hotel role.
2. Gemini extracts the room, event and issue reference. Backend rules check the sender's authority. Only QA can supply an inspection pass through chat.
3. An authorized blocking report can immediately hold a room. A cosmetic issue stays on the punch list. A reported fix creates a review task with the source message. Rejecting it leaves the existing hold in place.
4. Approval applies the evidence if still current. A repaired lock closes the matching issue only. A full QA pass and a kit pass are still required. Structured checklists can supply those results directly.
5. For tonight's unbooked rooms, both checks must pass with no open blockers for automatic availability. A manager can separately record a reasoned release override. Download **Available** on the dashboard for the current room list. The CSV includes operational details and should be reviewed before sharing.

## Build log

- The first local dashboard worked in about six minutes (17:02–17:08 UTC). About 3 hours 33 minutes elapsed from setup through the Cloud Run sign-in update, including iteration and deployment waits. This is wall time, not measured coding time.
- Codex implemented the React interface, FastAPI rules, tests and deployment. Gemini 3.1 Flash-Lite interpreted free-text updates so the backend could enforce permissions and room status consistently.
- One Codex task was to prevent unauthorized or stale release approvals. Tests submitted release messages from non-QA and unknown senders and changed room evidence before approval. The complete backend and deployment suite passed 35 tests.
- A live Gemini test missed an explicit issue ID. A deterministic fallback recovered the ID from the message and a fresh authorized approval succeeded.

