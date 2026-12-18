import { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query";
import {
  Building2,
  DoorOpen,
  Download,
  CalendarDays,
  CircleCheck,
  ShieldAlert,
  ArrowUpRight,
  Upload,
  Inbox,
  Sparkles,
  Send,
  MessagesSquare,
  X,
  LogOut,
  ChevronRight,
  Layers,
} from "lucide-react";
import "./style.css";
type Hotel = { id: number; name: string; user: string; role: string };
type Msg = {
  mine?: boolean;
  id: number;
  sender: string;
  sender_name?: string;
  body: string;
  state: string;
  at: string;
};
type Action = {
  id: number;
  source: Msg;
  payload: { quote: string; kind: string; rooms: string[]; ref: string };
  decision: string;
};
type Room = {
  override?: "BLOCK" | "RELEASE" | null;
  evaluated_status: string;
  decisions?: { action: string; reason: string; actor: string; at: string }[];

  id: number;
  version: number;
  number: string;
  status: string;
  QA: string;
  KIT: string;
  reasons: string[];
  owners?: string[];
  issues: {
    id: number;
    ref: string;
    description: string;
    severity: string;
    state: string;
    association: string;
  }[];
  history: {
    ref: string | null;
    items: Record<string, boolean>;
    message: number | null;
    actor: string;
    kind: string;
    result: string;
    note: string;
    at: string;
  }[];
};
type Data = {
  rooms: Room[];
  actions: Action[];
  messages: Msg[];
  tasks: { id: number; event: Action; snapshot: Record<string, unknown> }[];
  sop: string[];
};
const client = new QueryClient({
  defaultOptions: { queries: { retry: false } },
});
const root = createRoot(document.getElementById("root")!);
const base = import.meta.env.VITE_API_URL || "";
const sessionKey = "lyor.session";
let token = "";
async function api<T>(path: string, data?: unknown): Promise<T> {
  const res = await fetch(base + "/api/" + path, {
    headers: { Authorization: token, "Content-Type": "application/json" },
    method: data ? "POST" : "GET",
    body: JSON.stringify(data),
  });
  const json = await res.json();
  if (!res.ok)
    throw Error(
      typeof json.detail === "string"
        ? json.detail
        : "Please check your inputs or sign in again.",
    );
  return json;
}
const label = (s: string) =>
  s
    .replaceAll("_", " ")
    .toLowerCase()
    .replace(/^./, (c) => c.toUpperCase());
const time = (s: string) =>
  new Date(s).toLocaleTimeString("en-GB", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
  });
function download(list: Room[], status: string) {
  exportCsv(status, [
    [
      "Room",
      "Status",
      "QA",
      "Kit",
      "Manager override",
      "Responsible",
      "Open blockers",
      "Actions",
    ],
    ...list.map((r) => [
      r.number,
      r.status,
      r.QA,
      r.KIT,
      r.override || "",
      r.owners?.join(", ") || "",
      r.issues
        .filter((i) => i.severity === "BLOCKING" && i.state !== "RESOLVED")
        .map((i) => i.description)
        .join(" / "),
      r.reasons.join(" / "),
    ]),
  ]);
}
function exportCsv(status: string, rows: string[][]) {
  const csv = rows
    .map((row) =>
      row
        .map(
          (v) => '"' + v.replace(/^[=+@-]/, "'$&").replaceAll('"', '""') + '"',
        )
        .join(","),
    )
    .join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  a.download = status + ".csv";
  a.click();
  URL.revokeObjectURL(a.href);
}
function PendingAction({ message }: { message: string }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className="pendingAction"
      aria-label={message}
      onCancel={(e) => e.preventDefault()}
    >
      <div role="status">
        <span
          className="savingSpinner motion-safe:animate-spin"
          aria-hidden="true"
        />
        {message}
      </div>
    </dialog>
  );
}
function Login() {
  const config = useQuery({
    queryKey: ["config"],
    queryFn: () => api<{ demo: boolean; url: string; anon: string }>("config"),
  });
  const [signing, setSigning] = useState(false);
  const [account, set] = useState("");
  const [error, err] = useState("");
  const cfg = config.data;
  const scope = cfg?.demo ? "demo" : cfg?.url;
  useEffect(() => {
    if (!scope) return;
    const saved = sessionStorage.getItem(sessionKey);
    if (!saved) return;
    try {
      const session = JSON.parse(saved);
      if (
        session.scope === scope &&
        typeof session.token === "string" &&
        session.token.startsWith(cfg?.demo ? "Demo " : "Bearer ") &&
        (cfg?.demo || session.expiresAt > Date.now())
      ) {
        token = session.token;
        set(token);
        return;
      }
    } catch {
      // Discard malformed session data.
    }
    sessionStorage.removeItem(sessionKey);
  }, [scope, cfg?.demo]);
  function enter(s: string, expiresAt?: number) {
    if (s)
      sessionStorage.setItem(
        sessionKey,
        JSON.stringify({ scope, token: s, expiresAt }),
      );
    else sessionStorage.removeItem(sessionKey);
    token = s;
    set(s);
  }
  if (account)
    return (
      <Home
        logout={() => {
          client.clear();
          enter("");
        }}
      />
    );
  return (
    <main className="login">
      <h1>◈ Lyor</h1>
      <p>{config.error?.message || error || "Room handover"}</p>
      {cfg?.demo
        ? Object.entries({
            manager: "Operations manager",
            dev: "Dev · QA inspector",
            meera: "Meera · Kit manager",
          }).map(([s, n]) => (
            <button key={s} onClick={() => enter("Demo " + s + "_001")}>
              {n}
              <ChevronRight />
            </button>
          ))
        : cfg && (
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                if (signing) return;
                setSigning(true);
                err("");
                try {
                  const res = await fetch(
                    cfg.url + "/auth/v1/token?grant_type=password",
                    {
                      method: "POST",
                      headers: {
                        apikey: cfg.anon,
                        "Content-Type": "application/json",
                      },
                      body: JSON.stringify(
                        Object.fromEntries(new FormData(e.currentTarget)),
                      ),
                    },
                  );
                  if (!res.ok) throw Error();
                  const session = await res.json();
                  enter(
                    "Bearer " + session.access_token,
                    session.expires_at
                      ? session.expires_at * 1000
                      : Date.now() + session.expires_in * 1000,
                  );
                } catch {
                  err("Sign-in failed");
                } finally {
                  setSigning(false);
                }
              }}
            >
              <input required name="email" type="email" placeholder="Email" />
              <input
                required
                type="password"
                name="password"
                placeholder="Password"
              />
              <button disabled={signing}>
                {signing ? "Signing in…" : "Sign in"}
              </button>
            </form>
          )}
    </main>
  );
}
function Home({ logout }: { logout: () => void }) {
  const hotels = useQuery({
    queryKey: ["hotels"],
    queryFn: () => api<Hotel[]>("hotels"),
  });
  const [id, set] = useState(0);
  const hotel = hotels.data?.find((x) => x.id === id) || hotels.data?.[0];
  return (
    <>
      <header>
        <nav>
          <strong>
            <Layers /> Lyor
          </strong>
          <Building2 />
          <select aria-label="Hotel" onChange={(e) => set(+e.target.value)}>
            {hotels.data?.map((h) => (
              <option key={h.id} value={h.id}>
                {h.name}
              </option>
            ))}
          </select>
          <span className="grow" />
          {hotel?.user}
          <button title="Sign out" onClick={logout}>
            <LogOut />
          </button>
        </nav>
      </header>
      {hotel ? (
        <Dashboard key={hotel.id} h={hotel} />
      ) : (
        <LoadingState error={hotels.error} text="Loading hotel access…" />
      )}
    </>
  );
}
function LoadingState({ error, text }: { error: Error | null; text: string }) {
  return (
    <main className="loading-state" role={error ? "alert" : "status"}>
      {!error && (
        <span
          aria-hidden="true"
          className="size-6 rounded-full border-2 border-indigo-200 border-t-indigo-700 motion-safe:animate-spin"
        />
      )}
      {error?.message || text}
    </main>
  );
}
const stats = [
  ["TOTAL", "Total rooms", DoorOpen],
  ["BOOKED", "Booked", CalendarDays],
  ["AVAILABLE", "Available", CircleCheck],
  ["BLOCKED", "Blocked", ShieldAlert],
] as const;
function Dashboard({ h }: { h: Hotel }) {
  const prefix = h.id + "/";
  const [issuesPage, showIssues] = useState(false);
  const query = useQuery({
    queryKey: ["dashboard", h.id],
    enabled: !issuesPage,
    queryFn: () => api<Data>(prefix + "dashboard"),
    refetchInterval: 7000,
  });
  const [draft, write] = useState("");
  const [requestId, renew] = useState(() => crypto.randomUUID());
  const [tab, T] = useState(0),
    [filter, F] = useState("TOTAL"),
    [room, R] = useState<Room>(),
    [paste, P] = useState(false),
    [error, E] = useState(""),
    [busy, B] = useState(false);
  const d = query.data,
    manager = h.role === "MANAGER";
  const [progress, setProgress] = useState("");
  async function post(path: string, data: unknown) {
    if (busy) return;
    setProgress(
      path === "import"
        ? "Importing messages…"
        : path.startsWith("retry/")
          ? "Retrying analysis…"
          : path.startsWith("review/")
            ? "Saving decision…"
            : path.includes("/resolve/")
              ? "Resolving issue…"
              : path.endsWith("/issues")
                ? "Reporting issue…"
                : path.startsWith("check/")
                  ? "Saving checklist…"
                  : "Updating room…",
    );
    B(true);
    E("");
    try {
      await api(prefix + path, data);
      setProgress("Refreshing rooms…");
      const refreshed = await query.refetch();
      if (refreshed.error)
        E(
          "Saved, but rooms could not refresh. Reload to see the latest changes.",
        );
      R(undefined);
      P(false);
    } catch (x) {
      E(String(x));
    } finally {
      B(false);
    }
  }
  const navigation = manager && (
    <div className="tabs pages">
      <button
        className={!issuesPage ? "active" : ""}
        onClick={() => showIssues(false)}
      >
        Dashboard
      </button>
      <button
        className={issuesPage ? "active" : ""}
        onClick={() => showIssues(true)}
      >
        Issues
      </button>
    </div>
  );
  if (manager && issuesPage)
    return (
      <main>
        {navigation}
        <Issues hotel={h.id} />
      </main>
    );
  if (!d) return <LoadingState error={query.error} text="Loading rooms…" />;

  const scope = d.rooms.filter((r) => r.status !== "EXCLUDED");
  const list = (s: string) =>
    s === "TOTAL" ? scope : d.rooms.filter((r) => r.status === s);
  const visible = manager
    ? list(filter)
    : scope
        .filter((r) => r.status !== "BOOKED")
        .sort(
          (a, b) =>
            Number(a[h.role as "QA" | "KIT"] === "PASSED") -
            Number(b[h.role as "QA" | "KIT"] === "PASSED"),
        );
  const alert = error || query.error?.message;
  return (
    <main>
      {navigation}
      <div className="line">
        <div>
          <small>09 FEB 2027 · IST</small>
          <h1>
            {manager
              ? "Operations dashboard"
              : h.role === "QA"
                ? "QA inspections"
                : "Kit verification"}
          </h1>
        </div>
        {manager && (
          <button className="primary" onClick={() => P(true)}>
            <Upload /> Import chat
          </button>
        )}
      </div>
      {alert && <aside>{alert}</aside>}
      {!manager && (
        <section className="box">
          <div className="tabs">
            <button className={!tab ? "active" : ""} onClick={() => T(0)}>
              <DoorOpen />
              Rooms
            </button>
            <button className={tab ? "active" : ""} onClick={() => T(1)}>
              <MessagesSquare />
              Site chat
            </button>
          </div>
          {tab === 1 && (
            <>
              <form
                className="composer"
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!draft.trim() || busy) return;
                  setProgress("Sending update…");
                  B(true);
                  E("");
                  try {
                    await api(prefix + "site-chat", {
                      message: draft.trim(),
                      request_id: requestId,
                    });
                    write("");
                    renew(crypto.randomUUID());
                    await query.refetch();
                  } catch (x) {
                    E(String(x));
                  } finally {
                    B(false);
                  }
                }}
              >
                <label htmlFor="update">
                  Post as {h.user} · {h.role === "QA" ? "QA" : "Kit manager"}
                </label>
                <textarea
                  id="update"
                  required
                  maxLength={6000}
                  disabled={busy}
                  value={draft}
                  onChange={(e) => {
                    write(e.target.value);
                    renew(crypto.randomUUID());
                  }}
                  placeholder={
                    h.role === "QA"
                      ? "Include a room number and any defect reference…"
                      : "Include the room number and which items you received…"
                  }
                />
                <div>
                  <span>Visible to the hotel team</span>
                  <button className="primary" disabled={busy || !draft.trim()}>
                    <Send />
                    {busy ? "Sending…" : "Send update"}
                  </button>
                </div>
              </form>
              <div className="chatFeed" aria-live="polite">
                {d.messages.map((m) => (
                  <div key={m.id} className="entry">
                    <b>{m.mine ? "You" : m.sender_name || m.sender}</b> ·{" "}
                    {time(m.at)} IST
                    <span className="chatState">
                      {m.state === "FAILED"
                        ? "Analysis failed · manager can retry"
                        : m.state === "PENDING"
                          ? "Processing…"
                          : label(m.state)}
                    </span>
                    <p>{m.body}</p>
                  </div>
                ))}
              </div>
            </>
          )}
        </section>
      )}
      {manager && (
        <>
          <section className="grid grid-cols-2 md:grid-cols-4 gap-4">
            {stats.map(([s, n, Icon]) => (
              <article key={s} className={s}>
                <button
                  aria-label={"Download " + n}
                  onClick={() => download(list(s), s)}
                >
                  <Download />
                </button>
                <button className="stat" onClick={() => F(s)}>
                  <span>
                    <Icon />
                    {n}
                  </span>
                  <b>{list(s).length}</b>
                </button>
              </article>
            ))}
          </section>
          <div className="sub">
            <button onClick={() => F("PENDING_INSPECTION")}>
              {list("PENDING_INSPECTION").length} pending inspection
            </button>{" "}
            ·{" "}
            <button onClick={() => F("EXCLUDED")}>
              {list("EXCLUDED").length} outside scope <ArrowUpRight />
            </button>
          </div>
          <section className="box">
            <div className="tabs">
              {[Inbox, Sparkles, MessagesSquare].map((Icon, i) => (
                <button
                  key={i}
                  className={tab === i ? "active" : ""}
                  onClick={() => T(i)}
                >
                  <Icon />
                  {
                    [
                      "Tasks (" + d.tasks.length + ")",
                      "AI actions",
                      "Site updates",
                    ][i]
                  }
                </button>
              ))}
            </div>
            <div className="feed">
              {tab === 0 &&
                (d.tasks.length ? (
                  d.tasks.map((t) => (
                    <div className="entry" key={t.id}>
                      <b>
                        Review {label(t.event.payload.kind)} · Room{" "}
                        {Object.keys(t.snapshot).join(", ")}
                      </b>
                      <p>
                        {t.event.source.sender_name || t.event.source.sender} ·{" "}
                        {time(t.event.source.at)} · “{t.event.source.body}”
                      </p>
                      <div className="line">
                        {Object.keys(t.snapshot).map((n) => (
                          <button
                            key={n}
                            onClick={() => R(scope.find((r) => r.number === n))}
                          >
                            Evidence {n} ↗
                          </button>
                        ))}
                        <button
                          disabled={busy}
                          onClick={() => {
                            const reason = prompt("Reason for rejection");
                            if (reason)
                              post("review/" + t.id, {
                                approve: false,
                                reason,
                              });
                          }}
                        >
                          Reject
                        </button>
                        <button
                          disabled={busy}
                          className="primary"
                          onClick={() =>
                            post("review/" + t.id, { approve: true })
                          }
                        >
                          Approve fact
                        </button>
                      </div>
                    </div>
                  ))
                ) : (
                  <div className="empty">
                    <CircleCheck />
                    No pending approvals
                  </div>
                ))}
              {tab === 1 &&
                (d.actions.length ? (
                  d.actions.map((a) => (
                    <div key={a.id} className="entry">
                      <b>
                        {label(a.payload.kind)} · {a.payload.rooms.join(", ")} ·{" "}
                        {a.decision}
                      </b>
                      <p>
                        {a.source.sender_name || a.source.sender} ·{" "}
                        {time(a.source.at)} · {a.source.body}
                      </p>
                    </div>
                  ))
                ) : (
                  <div className="empty">No AI actions yet</div>
                ))}
              {tab === 2 &&
                d.messages.map((m) => (
                  <div key={m.id} className="entry">
                    <b>
                      {m.sender_name || m.sender} · {time(m.at)}
                    </b>{" "}
                    · {label(m.state)}
                    <p>{m.body}</p>
                    {["FAILED", "PENDING"].includes(m.state) && (
                      <button
                        disabled={busy}
                        onClick={() => post("retry/" + m.id, {})}
                      >
                        Retry extraction
                      </button>
                    )}
                  </div>
                ))}
            </div>
          </section>
        </>
      )}
      {(manager || tab === 0) && (
        <>
          <div className="line">
            <h2>
              {manager && filter !== "TOTAL" ? label(filter) : "Rooms"} ·{" "}
              {visible.length}
            </h2>
            {manager && (
              <div className="segments" aria-label="Filter rooms">
                {["TOTAL", "AVAILABLE", "BLOCKED"].map((s) => (
                  <button
                    key={s}
                    aria-pressed={filter === s}
                    onClick={() => F(s)}
                  >
                    {s === "TOTAL" ? "All rooms" : label(s)}
                  </button>
                ))}
              </div>
            )}
          </div>
          <section className="box scroll">
            <table>
              <thead>
                <tr>
                  {["Room", "QA", "Kit", "Status", "Next action", ""].map(
                    (n) => (
                      <th key={n}>{n}</th>
                    ),
                  )}
                </tr>
              </thead>
              <tbody>
                {visible.map((r) => (
                  <tr key={r.id} onClick={() => R(r)}>
                    <td>
                      <button>{r.number}</button>
                    </td>
                    <td>{label(r.QA)}</td>
                    <td>{label(r.KIT)}</td>
                    <td>
                      <span className={"pill " + r.status}>
                        {label(r.status)}
                      </span>
                      {r.override && (
                        <small className="overrideTag">
                          Manager {r.override === "BLOCK" ? "hold" : "release"}
                        </small>
                      )}
                    </td>
                    <td>{r.reasons.join(" / ") || "—"}</td>
                    <td>
                      <button aria-label={"Manage room " + r.number}>
                        {manager && "Manage"}
                        <ChevronRight />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
      {busy && <PendingAction message={progress} />}
      {(room || paste) && (
        <dialog open>
          <section>
            <button
              className="float-right"
              onClick={() => {
                R(undefined);
                P(false);
              }}
            >
              <X />
            </button>
            {alert && <aside>{alert}</aside>}
            {paste && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  post(
                    "import",
                    Object.fromEntries(new FormData(e.currentTarget)),
                  );
                }}
              >
                <h2>Import site chat</h2>
                <p>9 February · IST · trusted demo transcript</p>
                <textarea
                  name="text"
                  required
                  placeholder="HH:MM | Name (role) | Message"
                />
                <button disabled={busy} className="primary">
                  Process messages
                </button>
              </form>
            )}
            {room && (
              <>
                <h2>Room {room.number}</h2>
                <dl className="roomFacts">
                  <dt>Handover status</dt>
                  <dd>
                    <span className={"pill " + room.status}>
                      {label(room.status)}
                    </span>
                  </dd>
                  {!!room.owners?.length && (
                    <>
                      <dt>Responsible</dt>
                      <dd>{room.owners.join(", ")}</dd>
                    </>
                  )}
                </dl>
                {!!room.reasons.length && (
                  <aside className="roomGuidance">
                    <b>
                      {room.override
                        ? "Manager decision and next steps"
                        : "Required action"}
                    </b>
                    {room.reasons.map((v, i) => (
                      <div key={i}>{v}</div>
                    ))}
                  </aside>
                )}
                {room.issues.map((i) => (
                  <div className="issueDetails" key={i.id}>
                    <dl>
                      <div>
                        <dt>Issue ID</dt>
                        <dd>{i.ref}</dd>
                      </div>
                      <div>
                        <dt>Severity</dt>
                        <dd>{label(i.severity)}</dd>
                      </div>
                      <div>
                        <dt>Issue status</dt>
                        <dd>{label(i.state)}</dd>
                      </div>
                      <div>
                        <dt>Description</dt>
                        <dd>{i.description}</dd>
                      </div>
                    </dl>
                    {h.role === "QA" &&
                      i.state !== "RESOLVED" &&
                      i.association === "CONFIRMED" && (
                        <button
                          className="resolveIssue"
                          disabled={busy}
                          onClick={() => {
                            const note = prompt(
                              "How was " +
                                i.ref +
                                " resolved? Enter a note to confirm.",
                            );
                            if (note?.trim())
                              post(
                                "rooms/" +
                                  room.id +
                                  "/resolve/" +
                                  i.id +
                                  "?version=" +
                                  room.version,
                                { note: note.trim() },
                              );
                          }}
                        >
                          Resolve {i.ref}
                        </button>
                      )}
                  </div>
                ))}
                {manager && !["BOOKED", "EXCLUDED"].includes(room.status) && (
                  <Decision
                    key={room.id}
                    room={room}
                    busy={busy}
                    save={(data) =>
                      post("rooms/" + room.id + "/override", data)
                    }
                  />
                )}
                {manager &&
                  room.decisions?.map((item, i) => (
                    <div key={i} className="entry">
                      <b>
                        {label(item.action)} · {item.actor}
                      </b>
                      <p>{item.reason}</p>
                      <small>
                        {new Date(item.at).toLocaleString("en-GB", {
                          timeZone: "Asia/Kolkata",
                        })}{" "}
                        IST
                      </small>
                    </div>
                  ))}
                {!manager && (
                  <RoomActions
                    key={room.id}
                    room={room}
                    role={h.role}
                    sop={d.sop}
                    busy={busy}
                    post={post}
                  />
                )}
                <h2>Evidence</h2>
                {room.history.map((x, i) => (
                  <details
                    className="checkEvidence"
                    key={i}
                    open={
                      manager &&
                      room.history.findIndex((y) => y.kind === x.kind) === i
                    }
                  >
                    <summary>
                      {x.ref} {x.kind} · {label(x.result)} · {time(x.at)}
                    </summary>
                    <p>
                      {x.actor} ·{" "}
                      {x.message
                        ? "Site chat"
                        : x.ref
                          ? "Imported result · Sample answers"
                          : "Submitted checklist"}
                    </p>
                    {x.note && <p>{x.note}</p>}
                    {Object.entries(x.items || {}).map(([key, value]) => (
                      <div key={key}>
                        {key}
                        <span
                          className={
                            "pill " + (value ? "AVAILABLE" : "BLOCKED")
                          }
                        >
                          {value ? "Pass" : "Fail"}
                        </span>
                      </div>
                    ))}
                    {x.message && <p>No item-level answers recorded.</p>}
                  </details>
                ))}
              </>
            )}
          </section>
        </dialog>
      )}
    </main>
  );
}
root.render(
  <QueryClientProvider client={client}>
    <Login />
  </QueryClientProvider>,
);

function Decision({
  room,
  busy,
  save,
}: {
  room: Room;
  busy: boolean;
  save: (data: unknown) => void;
}) {
  const release = room.status === "BLOCKED";
  const exception = release && room.evaluated_status !== "AVAILABLE";
  const [reason, setReason] = useState("");
  const [ack, setAck] = useState(false);
  return (
    <form
      className="decision"
      onSubmit={(e) => {
        e.preventDefault();
        save({
          action: release ? "RELEASE" : "BLOCK",
          version: room.version,
          reason: reason.trim(),
          acknowledge: ack,
        });
      }}
    >
      <b>Manager override</b>
      <p>
        {exception
          ? "This will mark the room available despite unmet checks. Open issues stay on record. New room evidence cancels this exception."
          : release
            ? "Remove the manager hold and make this room available."
            : "This room will stay blocked until a manager releases it."}
      </p>
      <label htmlFor="reason">Reason (required)</label>
      <textarea
        id="reason"
        required
        maxLength={500}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        placeholder={
          release
            ? "Why can this room be released?"
            : "Why should this room be held?"
        }
      />
      {exception && (
        <label>
          <input
            type="checkbox"
            required
            checked={ack}
            onChange={(e) => setAck(e.target.checked)}
          />
          I have reviewed the unmet checks and authorize this exception.
        </label>
      )}
      <button
        className={release && !exception ? "primary" : "primary danger"}
        disabled={busy || !reason.trim() || (exception && !ack)}
      >
        {busy ? "Saving…" : release ? "Release room" : "Block room"}
      </button>
    </form>
  );
}

function RoomActions({
  room,
  role,
  sop,
  busy,
  post,
}: {
  room: Room;
  role: string;
  sop: string[];
  busy: boolean;
  post: (path: string, data: unknown) => Promise<void>;
}) {
  const [mode, choose] = useState<"EDIT" | "BLOCKING" | "COSMETIC" | null>(
    null,
  );
  const [text, setText] = useState("");
  const [changes, setChanges] = useState<Record<string, boolean>>({});
  const latest = room.history.find((x) => x.kind === role);
  const original = latest?.items ?? {};
  const complete = sop.every((k) => typeof original[k] === "boolean");
  const answers = { ...original, ...changes };
  const editing = mode === "EDIT";
  const blocking = mode === "BLOCKING";
  return (
    <section className="roomActions">
      <h2>{role === "QA" ? "QA" : "Kit"} checklist</h2>
      {latest?.ref && <p>Sample answers · {latest.ref}</p>}
      {latest?.message && (
        <p>Confirmed by site chat. No individual answers recorded.</p>
      )}
      {(!mode || editing) && (
        <div className="checklist checkEvidence">
          {sop.map((k) => (
            <label key={k}>
              {k}
              {editing ? (
                <select
                  disabled={busy}
                  value={
                    answers[k] === undefined ? "" : answers[k] ? "pass" : "fail"
                  }
                  onChange={(e) => {
                    const next = { ...changes };
                    const pass = e.target.value === "pass";
                    if (pass === original[k]) delete next[k];
                    else next[k] = pass;
                    setChanges(next);
                  }}
                >
                  <option disabled value="">
                    Select
                  </option>
                  <option value="pass">Pass</option>
                  <option value="fail">Fail</option>
                </select>
              ) : answers[k] === undefined ? (
                <span>—</span>
              ) : (
                <span
                  className={"pill " + (answers[k] ? "AVAILABLE" : "BLOCKED")}
                >
                  {answers[k] ? "Pass" : "Fail"}
                </span>
              )}
            </label>
          ))}
        </div>
      )}
      {!mode ? (
        <div className="actionChoices">
          <button onClick={() => choose("EDIT")}>
            {complete ? "Edit checklist" : "Complete checklist"}
          </button>
          <button onClick={() => choose("BLOCKING")}>Add blocking issue</button>
          <button onClick={() => choose("COSMETIC")}>
            Add cosmetic punch-list item
          </button>
        </div>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (editing)
              post("check/" + room.id, {
                partial: complete,
                items: changes,
                version: room.version,
              });
            else
              post("rooms/" + room.id + "/issues", {
                severity: mode,
                description: text.trim(),
                version: room.version,
              });
          }}
        >
          {!editing && (
            <>
              <label htmlFor="issueText">
                {blocking ? "Blocking issue" : "Cosmetic punch-list item"}
              </label>
              <textarea
                id="issueText"
                required
                maxLength={1000}
                disabled={busy}
                placeholder="Describe what you found"
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
              <p>
                {blocking
                  ? "This blocks the room immediately."
                  : "Room availability will stay the same."}{" "}
                Checklist answers will stay unchanged.
              </p>
            </>
          )}
          <div className="line">
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                choose(null);
                setText("");
                setChanges({});
              }}
            >
              Cancel
            </button>
            <button
              className={blocking ? "primary danger" : "primary"}
              disabled={
                busy ||
                (editing
                  ? !Object.keys(changes).length ||
                    sop.some((k) => answers[k] === undefined)
                  : !text.trim())
              }
            >
              {busy
                ? "Saving…"
                : editing
                  ? "Save checklist"
                  : blocking
                    ? "Block room"
                    : "Add to punch list"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

type Issue = {
  id: number;
  ref: string;
  severity: string;
  state: string;
  description: string;
  rooms: string[];
  possible: boolean;
  reporter: string;
  assignee: number | null;
  revision: number;
  reported: string | null;
  resolved: string | null;
  source: string;
  evidence: string | null;
  events: { actor: string; event: string; note: string; at: string }[];
};
function stamp(at: string | null) {
  return at
    ? new Date(at).toLocaleString("en-GB", {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "Asia/Kolkata",
      }) + " IST"
    : "Not recorded";
}
function nextStep(i: Issue) {
  if (i.state === "RESOLVED") return "No further action required.";
  if (i.possible) return "Ask QA to identify the affected room.";
  if (i.severity === "COSMETIC")
    return "Complete the punch-list work and ask QA to confirm.";
  return i.state === "REPAIR_REPORTED"
    ? "Ask QA to check the repair and close the issue if fixed."
    : "Arrange a repair and QA verification.";
}
function Issues({ hotel }: { hotel: number }) {
  const endpoint = hotel + "/issues";
  const q = useQuery({
    queryKey: ["issues", hotel],
    queryFn: () =>
      api<{ issues: Issue[]; people: Record<number, string> }>(endpoint),
    refetchInterval: 10000,
  });
  const [severity, S] = useState("BLOCKING"),
    [room, R] = useState(""),
    [status, F] = useState(""),
    [text, T] = useState(""),
    [selected, open] = useState<number>(),
    [pending, setPending] = useState<string | null>(null),
    [error, E] = useState("");
  const busy = pending !== null;
  const data = q.data;
  if (!data)
    return (
      <div className="empty" role="status">
        {q.error?.message || "Loading issues…"}
      </div>
    );
  const { issues, people } = data;
  const active = issues.find((i) => i.id === selected);
  const assigned = (i: Issue) =>
    i.assignee ? people[i.assignee] || "Former team member" : "Unassigned";
  const numbers = [...new Set(issues.flatMap((i) => i.rooms))].sort();
  const result = issues
    .filter(
      (i) =>
        i.severity === severity &&
        (!room || i.rooms.includes(room)) &&
        (!status || i.state === status) &&
        [i.ref, i.description, ...i.rooms]
          .join(" ")
          .toLowerCase()
          .includes(text.trim().toLowerCase()),
    )
    .sort(
      (a, b) =>
        Number(a.state === "RESOLVED") - Number(b.state === "RESOLVED") ||
        b.id - a.id,
    );
  function reset() {
    T("");
    R("");
    F("");
  }
  async function assign(i: Issue, value: string) {
    if (busy) return;
    setPending(value);
    E("");
    try {
      await api(endpoint + "/" + i.id + "/assign", {
        user_id: value ? Number(value) : null,
        revision: i.revision,
      });
      const refreshed = await q.refetch();
      if (refreshed.error)
        E("Assignment saved. Reload to see the latest issue details.");
    } catch (e) {
      E(String(e));
      await q.refetch();
    } finally {
      setPending(null);
    }
  }
  return (
    <>
      <div className="line">
        <h1>Issues</h1>
        <button
          className="primary"
          disabled={!result.length}
          onClick={() =>
            exportCsv(severity + "-issues", [
              [
                "Issue ID",
                "Rooms",
                "Association",
                "Description",
                "Reported by",
                "Reported at",
                "Source",
                "Assigned to",
                "Status",
                "Next action",
                "Resolved at",
              ],
              ...result.map((i) => [
                i.ref,
                i.rooms.join(", "),
                i.possible ? "Possible" : "Confirmed",
                i.description,
                i.reporter,
                stamp(i.reported),
                i.source,
                assigned(i),
                label(i.state),
                nextStep(i),
                i.resolved ? stamp(i.resolved) : "",
              ]),
            ])
          }
        >
          <Download />
          Download CSV
        </button>
      </div>
      {q.error && <aside>{q.error.message}</aside>}
      <section className="box">
        <div className="tabs">
          {["BLOCKING", "COSMETIC"].map((s) => (
            <button
              key={s}
              className={severity === s ? "active" : ""}
              onClick={() => {
                S(s);
                reset();
              }}
            >
              {s === "BLOCKING" ? <ShieldAlert /> : <Sparkles />}
              {label(s)} ({issues.filter((i) => i.severity === s).length})
            </button>
          ))}
        </div>
        <div className="issueFilters">
          <input
            type="search"
            placeholder="Search issue ID, description or room"
            aria-label="Search issues"
            value={text}
            onChange={(e) => T(e.target.value)}
          />
          <select
            value={room}
            aria-label="Room"
            onChange={(e) => R(e.target.value)}
          >
            <option value="">All rooms</option>
            {numbers.map((n) => (
              <option key={n} value={n}>
                Room {n}
              </option>
            ))}
          </select>
          <select
            value={status}
            aria-label="Issue status"
            onChange={(e) => F(e.target.value)}
          >
            <option value="">All statuses</option>
            {["OPEN", "REPAIR_REPORTED", "RESOLVED"].map((s) => (
              <option key={s} value={s}>
                {label(s)}
              </option>
            ))}
          </select>
          {(text || room || status) && <button onClick={reset}>Clear</button>}
        </div>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                {[
                  "Issue ID",
                  "Rooms",
                  "Description",
                  "Reported by",
                  "Assigned to",
                  "Status",
                  "",
                ].map((t) => (
                  <th key={t}>{t}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {result.map((i) => (
                <tr
                  key={i.id}
                  onClick={() => {
                    open(i.id);
                    E("");
                  }}
                >
                  <td>
                    <button>{i.ref}</button>
                  </td>
                  <td>
                    {i.rooms.join(", ")}
                    {i.possible && (
                      <small className="overrideTag">Possible</small>
                    )}
                  </td>
                  <td className="issueText">{i.description}</td>
                  <td>{i.reporter}</td>
                  <td>{assigned(i)}</td>
                  <td>
                    <span
                      className={
                        "pill " +
                        (i.state === "RESOLVED"
                          ? "AVAILABLE"
                          : i.state === "REPAIR_REPORTED"
                            ? "BOOKED"
                            : severity === "BLOCKING"
                              ? "BLOCKED"
                              : "")
                      }
                    >
                      {label(i.state)}
                    </span>
                  </td>
                  <td>
                    <ChevronRight />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!result.length && <div className="empty">No matching issues</div>}
      </section>
      {active && (
        <dialog
          open
          aria-label="Issue details"
          onKeyDown={(e) => {
            if (!busy && e.key === "Escape") open(undefined);
          }}
        >
          <section>
            <button
              className="float-right"
              aria-label="Close issue"
              disabled={busy}
              autoFocus
              onClick={() => open(undefined)}
            >
              <X />
            </button>
            <h2>Issue {active.ref}</h2>
            <dl className="roomFacts">
              <dt>Severity</dt>
              <dd>{label(active.severity)}</dd>
              <dt>Status</dt>
              <dd>{label(active.state)}</dd>
              <dt>{active.possible ? "Possible rooms" : "Affected rooms"}</dt>
              <dd>{active.rooms.join(", ")}</dd>
              <dt>Reported by</dt>
              <dd>{active.reporter}</dd>
              <dt>Source</dt>
              <dd>{active.source}</dd>
              <dt>Reported at</dt>
              <dd>{stamp(active.reported)}</dd>
              {active.resolved && (
                <>
                  <dt>Resolved at</dt>
                  <dd>{stamp(active.resolved)}</dd>
                </>
              )}
            </dl>
            <b>Description</b>
            <p>{active.description}</p>
            <label>
              Assigned to
              <select
                disabled={busy || active.state === "RESOLVED"}
                aria-busy={busy}
                value={pending ?? active.assignee ?? ""}
                onChange={(e) => assign(active, e.target.value)}
              >
                <option value="">Unassigned</option>
                {Object.entries(people).map(([id, name]) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            {busy && (
              <div className="assignmentProgress" role="status">
                <span
                  className="savingSpinner motion-safe:animate-spin"
                  aria-hidden="true"
                />
                {pending
                  ? "Assigning to " + people[Number(pending)] + "…"
                  : "Removing assignment…"}
              </div>
            )}
            {error && <aside role="alert">{error}</aside>}
            <b>Next action</b>
            <p>{nextStep(active)}</p>
            {active.evidence && (
              <details className="checkEvidence">
                <summary>View original message</summary>
                <p>{active.evidence}</p>
              </details>
            )}
            <h2 className="mt-6">Activity history</h2>
            {active.events.map((event, index) => (
              <div key={index} className="entry">
                <b>
                  {event.event} · {event.actor}
                </b>
                <p>{stamp(event.at)}</p>
                {event.note}
              </div>
            ))}
            {!active.events.length && (
              <p>
                Reported by {active.reporter} · {stamp(active.reported)}
              </p>
            )}
          </section>
        </dialog>
      )}
    </>
  );
}
