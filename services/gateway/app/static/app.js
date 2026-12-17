// Smart Hospital web app. All text is set through DOM nodes, never innerHTML, so stored text cannot run as code.
import { h, panel, table } from "./charts.js";

// line icons, 24 x 24, drawn as DOM nodes
const ICONS = {
  chat: "M4 5h16v11H9l-5 4z", calendar: "M4 6h16v14H4zM4 10h16M8 3v5M16 3v5", record: "M6 3h9l4 4v14H6zM9 12h7M9 16h7M14 3v5h5", bill: "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6",
  mail: "M3 6h18v13H3zM3 7l9 7 9-7", desk: "M3 19h18M5 19a7 7 0 0 1 14 0M12 12V9M10 8h4", people: "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM3 20c0-4 2.700-6 6-6s6 2 6 6M16 4.500a3.500 3.500 0 0 1 0 6M17.500 14.500c2.200.8 3.500 2.600 3.500 5.500",
  clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3.500 2", bed: "M3 18V6M3 14h18v4M21 14v-2a3 3 0 0 0-3-3h-8v5M6.500 11.500a1.500 1.500 0 1 0 0-3 1.500 1.500 0 0 0 0 3z", pulse: "M3 12h4l2.500-6 4 12 2.500-6h5",
  check: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM8 12.500l2.700 2.700L16 9.500", flask: "M10 3v6L4.500 19a1.500 1.500 0 0 0 1.300 2h12.400a1.500 1.500 0 0 0 1.300-2L14 9V3M8.500 3h7M7.500 15h9", pill: "M10.500 20a5 5 0 0 1-7-7l6.500-6.500a5 5 0 0 1 7 7zM7 10l7 7",
  box: "M4 8l8-4 8 4v9l-8 4-8-4zM4 8l8 4 8-4M12 12v9", chart: "M4 20V4M4 20h16M8 16v-4M12 16V8M16 16v-6", agent: "M6 9h12v9H6zM12 9V5M9.500 13h.01M14.500 13h.01M3 12v3M21 12v3", queue: "M4 6h16M4 12h16M4 18h10", out: "M14 4h5v16h-5M4 12h11M11 8l4 4-4 4", cross: "M9.500 4h5v5.500H20v5h-5.500V20h-5v-5.500H4v-5h5.500z",
};
const icon = (n) => { const e = document.createElementNS("http://www.w3.org/2000/svg", "svg"), q = document.createElementNS("http://www.w3.org/2000/svg", "path"); e.setAttribute("viewBox", "0 0 24 24"); e.setAttribute("class", "icon"); e.setAttribute("aria-hidden", "true"); q.setAttribute("d", ICONS[n] || ICONS.queue); e.append(q); return e; };
const ICON_OF = { "Concierge": "chat", "My appointments": "calendar", "My record": "record", "My bills": "bill", "Messages": "mail", "Front desk": "desk", "Patients": "people", "Waiting room": "clock", "Beds and wards": "bed", "My patients": "people", "Approvals": "check", "Lab orders": "flask", "Prescriptions": "pill", "Stock": "box", "Billing": "bill", "Operations brief": "pulse", "Dashboards": "chart", "Agents": "agent", "Queues and alerts": "queue" };
const $ = (id) => document.getElementById(id);
let session = JSON.parse(sessionStorage.getItem("session") || "null");
let departments = [], doctors = [], timer = null;
const nice = (s) => String(s ?? "").replaceAll("_", " ");
const when = (t) => t ? new Date(t).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "–";
const cap = (t) => { const x = nice(t); return x.charAt(0).toUpperCase() + x.slice(1); };
const part = (t, o) => new Date(t).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", ...o });
const clock = (t) => part(t, { hour: "numeric", minute: "2-digit" }), dayName = (t) => part(t, { weekday: "long", day: "numeric", month: "long" }), isToday = (t) => dayName(t) === dayName(Date.now());
const mins = (t) => Math.max(0, Math.round((Date.now() - new Date(t)) / 6e4)), span = (m) => m < 60 ? `${m} min` : m < 1440 ? `${Math.floor(m / 60)} h ${m % 60}` : `${Math.floor(m / 1440)} d`;
const VISIT = { opd: "Outpatient", ipd: "Inpatient", emergency: "Emergency" }, URGENT = { emergency: "crit", urgent: "warn" };
const inr = (n) => "₹" + Number(n).toLocaleString("en-IN", { minimumFractionDigits: 2 });
const today = (plus = 0) => new Date(Date.now() + plus * 864e5 + 198e5).toISOString().slice(0, 10);

function toast(text, bad) {
  const d = h("div", { className: bad ? "bad" : "", role: bad ? "alert" : "status" }, text);
  $("toast").append(d);
  setTimeout(() => d.remove(), bad ? 8000 : 4500);
}

async function api(method, path, body) {
  const r = await fetch("/v1" + path, { method, headers: { "content-type": "application/json", ...(session ? { authorization: "Bearer " + session.access_token } : {}) }, body: body === undefined ? undefined : JSON.stringify(body) });
  const j = r.headers.get("content-type")?.includes("json") ? await r.json() : null;
  if (r.ok) return j;
  if (r.status === 401 && session) { session = null; sessionStorage.clear(); start(); }
  const e = j?.error || { message: "request failed (" + r.status + ")" };
  throw Object.assign(new Error(e.message), { code: e.code, ref: e.correlation_id });
}
const get = (p) => api("GET", p), post = (p, b = {}) => api("POST", p, b), put = (p, b) => api("PUT", p, b);

// run an action with a disabled button and a visible result
const act = (label, fn, cls = "") => h("button", { className: "btn " + cls, type: "button", onclick: async (ev) => {
  const b = ev.currentTarget;
  b.disabled = true;
  try { await fn(); } catch (e) { toast(`${e.message}${e.ref ? " (reference " + e.ref + ")" : ""}`, true); } finally { b.disabled = false; }
} }, label);
const field = (label, name, attrs = {}) => h("label", {}, label, h("input", { name, ...attrs }));
const select = (label, name, options, value) => h("label", {}, label, h("select", { name }, options.map((o) => {
  const [v, t] = Array.isArray(o) ? o : [o, cap(o)];
  return h("option", { value: v, selected: v === value }, t);
})));
const form = (fields, label, fn) => h("form", { onsubmit: async (ev) => {
  ev.preventDefault();
  const f = ev.currentTarget, b = f.querySelector("button[type=submit]");
  b.disabled = true;
  try { await fn(Object.fromEntries(new FormData(f)), f); } catch (e) { toast(`${e.message}${e.ref ? " (reference " + e.ref + ")" : ""}`, true); } finally { b.disabled = false; }
} }, fields, h("button", { className: "btn primary", type: "submit" }, label));
const card = (title, ...kids) => h("section", { className: "card" }, title && h("h2", {}, title), kids);
const STATE = { booked: "good", approved: "good", final: "good", closed: "good", paid: "good", checked_in: "warn", pending: "warn", draft: "warn", waiting: "warn", cancelled: "off", rejected: "crit", expired: "off" };
const tag = (t, k = STATE[t] || "") => h("span", { className: "tag " + k }, nice(t));
const empty = (t, i) => h("p", { className: "empty" }, i && icon(i), t);
const stats = (list) => h("div", { className: "stats" }, list.map(([n, t, bad]) => h("div", { className: bad ? "bad" : "" }, h("b", {}, String(n)), h("span", {}, t))));
const dayBox = (t, old) => h("span", { className: "day " + (old ? "old" : "") }, part(t, { weekday: "short" }), h("b", {}, part(t, { day: "numeric" })), part(t, { month: "short" }));
const waited = (t) => h("span", { className: "wait " + (mins(t) > 60 ? "late" : "") }, h("b", {}, span(mins(t))), h("span", {}, "waiting"));
const dept = (id) => departments.find((d) => d.code === id)?.name || cap(id);
const times = (items, choose) => h("div", {}, [...new Set(items.map((x) => x.doctor_name))].map((d) => h("div", { className: "doc" }, h("b", {}, d), h("div", { className: "slots" }, items.filter((x) => x.doctor_name === d).map((x) => act(clock(x.start), () => choose(x)))))));
// the middle half of the bar is the normal range, so a value outside is seen before it is read
const range = (x) => { const w = x.high - x.low, at = w > 0 ? Math.min(97, Math.max(3, 25 + 50 * (x.value - x.low) / w)) : 50; return h("div", { className: "range " + (x.flag === "normal" ? "" : "out"), role: "img", "aria-label": nice(x.flag) }, h("i"), h("u", { style: `left:${at}%` })); };
const labTable = (list) => rows(["Test", "Value", "Normal range", "", ""], list, (x) => { const r = x.low !== undefined && x.low !== null; return [x.name || x.code, h("b", {}, `${x.value} ${x.unit || ""}`), r ? `${x.low} to ${x.high}` : "", r ? range(x) : "", tag(x.flag, x.flag === "normal" ? "good" : "crit")]; }, "No results.");
const ai = (text, sources, note = "Prepared by an AI assistant. A person decides.") => h("div", { className: "ai" }, h("b", { className: "aihead" }, icon("agent"), "AI assistant"), text, h("small", {}, note, sources?.length ? " Sources: " + sources.join(", ") : ""));
const rows = (heads, list, fn, none) => list.length ? h("div", { className: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, heads.map((x) => h("th", {}, x)))), h("tbody", {}, list.map((x) => h("tr", {}, fn(x).map((c) => h("td", {}, c))))))) : empty(none);
const show = (title, sub, ...kids) => { clearInterval(timer); $("view").replaceChildren(h("header", { className: "head" }, h("div", {}, h("h1", {}, title), h("p", { className: "sub" }, sub)), h("time", {}, dayName(Date.now()))), ...kids.flat().filter(Boolean)); };
const deptOptions = () => departments.filter((d) => d.code !== "emergency").map((d) => [d.code, d.name]);
const doctorName = (id) => doctors.find((d) => d.id === id)?.name || id;

// ---------------------------------------------------------------- patient
let chatLog = [], chatId = crypto.randomUUID().slice(0, 13);
async function pConcierge() {
  const log = h("div", { className: "chat", "aria-live": "polite" }), next = h("div");
  const draw = () => { log.replaceChildren(...(chatLog.length ? chatLog : [{ text: "Hello! I can book, move or cancel an appointment, and answer questions about the hospital. How can I help?" }]).map((m) =>
    h("div", { className: `msg ${m.me ? "me" : ""} ${m.urgent ? "urgent" : ""}` }, m.text, !m.me && m.ai && h("small", {}, "AI assistant, not medical advice." + (m.sources?.length ? " Source: " + m.sources.join(", ") : ""))))); log.scrollTop = log.scrollHeight; };
  const visit = async () => {
    const a = (await get("/appointments")).items.filter((x) => x.status === "booked" && new Date(x.slot_start) > new Date()).sort((x, y) => x.slot_start < y.slot_start ? -1 : 1)[0];
    next.replaceChildren(card("Your next visit", a ? h("div", { className: "item" }, dayBox(a.slot_start), h("div", { className: "grow" }, h("b", {}, clock(a.slot_start) + ", " + dept(a.department)), h("span", { className: "muted" }, doctorName(a.doctor_id)))) : h("p", { className: "muted" }, "Nothing booked. Tell the assistant when you can come.")));
  };
  const send = async (text) => {
    chatLog.push({ me: true, text });
    draw();
    log.append(h("div", { className: "msg wait", "aria-label": "The assistant is writing" }, h("i"), h("i"), h("i"))); log.scrollTop = log.scrollHeight;
    try {
      const r = await post("/chat", { message: text, session_id: chatId });
      chatLog.push({ text: r.reply, sources: r.sources, ai: r.ai_generated, urgent: r.data.escalate });
    } catch (e) { chatLog.push({ text: "Sorry, that did not work: " + e.message }); }
    draw();
    visit().catch(() => {});
  };
  draw();
  const [pref] = await Promise.all([get("/chat/preferences"), visit()]);
  show("Concierge", "Book, move or cancel a visit in your own words.", h("div", { className: "cols lead" },
    h("section", { className: "card chatcard" }, h("div", { className: "chathead" }, h("span", { className: "face" }, icon("agent")), h("div", {}, h("b", {}, "CityCare assistant"), h("small", {}, "AI. It asks before it books anything."))), log,
      h("div", { className: "chips" }, ["I need a skin doctor tomorrow morning", "Visiting hours in intensive care?", "Cancel my appointment", "Explain my bill"].map((q) => h("button", { className: "btn", type: "button", onclick: () => send(q) }, q))),
      h("form", { className: "composer", onsubmit: (ev) => { ev.preventDefault(); const i = ev.currentTarget.message; if (i.value.trim()) { send(i.value.trim()); i.value = ""; } } },
        h("input", { name: "message", autocomplete: "off", maxLength: 1000, placeholder: "Write your message", "aria-label": "Your message" }), h("button", { className: "btn primary" }, "Send"))),
    h("div", {}, next, h("section", { className: "card sos" }, h("b", {}, "108"), h("p", {}, "Chest pain, trouble breathing or heavy bleeding? Call now, do not wait for a reply here.")),
      card("Language", form([select("Answer me in", "language", [["en", "English"], ["hi", "Hindi"], ["ta", "Tamil"]], pref.language),
        h("label", {}, h("input", { type: "checkbox", name: "consent", checked: pref.stored }), "Remember this for me")], "Save language", async (v) => {
        await put("/chat/preferences", { consent: !!v.consent, language: v.language }); toast(v.consent ? "Preference saved" : "Nothing is stored");
      })))));
  $("view").querySelector("[name=message]").focus();
}
async function pAppointments() {
  const mine = (await get("/appointments")).items, found = h("div");
  const next = mine.filter((a) => ["booked", "checked_in"].includes(a.status)).sort((a, b) => a.slot_start < b.slot_start ? -1 : 1), past = mine.filter((a) => !next.includes(a));
  const one = (old) => (a) => h("div", { className: "item" }, dayBox(a.slot_start, old), h("div", { className: "grow" }, h("b", {}, `${dept(a.department)}, ${clock(a.slot_start)}`), h("span", { className: "muted" }, doctorName(a.doctor_id))), tag(a.status),
    a.status === "booked" && act("Cancel visit", async () => { await post(`/appointments/${a.id}/cancel`); toast("Appointment cancelled"); pAppointments(); }, "danger"));
  show("My appointments", next.length ? `${next.length} coming up.` : "Nothing coming up.", h("div", { className: "cols lead" },
    h("div", {}, card("Coming up", next.length ? h("div", { className: "list" }, next.map(one(false))) : empty("No visit is booked. Choose a time to book one.", "calendar")), past.length ? card("Earlier", h("div", { className: "list" }, past.slice(0, 10).map(one(true)))) : null),
    card("Book a visit", form([select("Department", "department", deptOptions()), field("Date", "date", { type: "date", value: today(1), min: today() })], "Find times", async (v) => {
      const items = (await get(`/slots/search?department=${v.department}&date=${v.date}&limit=24`)).items;
      found.replaceChildren(items.length ? times(items, async (x) => { const a = await post("/appointments", { slot_id: x.slot_id, channel: "portal" }); toast(`Booked. Reference ${a.id}`); pAppointments(); }) :
        h("div", {}, empty("No free time on this day.", "calendar"), act("Join the waiting list", async () => { await post("/waiting-list", { department: v.department }); toast("You are on the waiting list"); })));
    }), found)));
}
async function pRecords() {
  const id = session.patient_id, [rep, sum, acc] = await Promise.all([get(`/lab/patients/${id}/reports`), get(`/patients/${id}/summary`), get(`/patients/${id}/audit`)]);
  show("My record", "Reports and summaries appear after a doctor has released them.",
    h("div", { className: "cols" }, card("Lab reports", rep.items.length ? rep.items.map((r) => [h("p", { className: "muted" }, "Order " + r.order_id), labTable(r.results), ai(r.explanation, r.sources, "Released by your doctor. Written with AI assistance.")]) : empty("No released report yet.", "flask")),
      card("Visit summaries", sum.summaries.length ? sum.summaries.map((x) => [h("p", {}, h("b", {}, cap(x.kind) + " summary"), h("span", { className: "muted" }, " " + when(x.created_at))), h("ul", {}, x.statements.map((t) => h("li", {}, t.text)))]) : empty("No approved summary yet.", "record"))),
    h("section", { className: "card tall" }, h("h2", {}, "Who has opened my record"), rows(["When", "Role", "Action", "Purpose"], acc.items, (a) => [when(a.at), cap(a.role), cap(a.action) + " " + nice(a.resource), cap(a.purpose)], "Nobody has opened it yet.")));
}
async function pBills() {
  const items = (await get("/invoices")).items, out = h("div"), due = items.reduce((n, i) => n + Number(i.balance), 0);
  show("My bills", "Invoices, and what they mean in plain words.", stats([[inr(due), "to pay"], [items.length, "invoices"], [items.filter((i) => i.status === "paid").length, "paid in full"]]), out,
    card("Invoices", items.length ? h("div", { className: "list" }, items.map((i) => h("div", { className: "item" }, h("span", { className: "dot" }, icon("bill")), h("div", { className: "grow" }, h("b", {}, inr(i.total)), h("span", { className: "muted" }, `${VISIT[i.type] || nice(i.type)} visit, ${i.id}`)), tag(i.status, i.status === "paid" ? "good" : "warn"),
      act("Explain this bill", async () => { out.replaceChildren(card("", empty("Preparing the explanation…"))); const r = await post("/workflows/bill-explanation", { input: { invoice_id: i.id } }); out.replaceChildren(ai(r.reply, r.sources, "AI explanation based on your invoice.")); }),
      act("Open PDF", async () => { const r = await fetch(`/v1/invoices/${i.id}/pdf`, { headers: { authorization: "Bearer " + session.access_token } }); if (!r.ok) throw new Error("The PDF is not available"); open(URL.createObjectURL(await r.blob())); })))) : empty("You have no bills.", "bill")));
}
async function inbox() {
  const items = (await get("/notifications")).items;
  show("Messages", "Reminders and notices. They are simulated and never leave the platform.", card("", items.length ? h("div", { className: "list" }, items.map((n) => h("div", { className: "item" }, h("span", { className: "dot" }, icon("mail")), h("div", { className: "grow" }, n.message, h("span", { className: "muted" }, when(n.sent_at || n.send_at))), tag(n.status)))) : empty("No messages.", "mail")));
}

// ---------------------------------------------------------------- reception
async function rPatients() {
  const list = h("div");
  const find = async (q) => { const r = (await get("/patients?q=" + encodeURIComponent(q))).items; list.replaceChildren(rows(["Name", "Born", "Gender", ""], r, (p) => [h("span", {}, h("b", {}, p.name), h("br"), h("span", { className: "muted" }, p.id)), p.dob, cap(p.gender), act("Book a visit", () => rBook(p))], "No patient found.")); };
  show("Patients", "Search by name, phone or id, or register a new patient.", h("div", { className: "cols lead" },
    card("Find a patient", h("form", { className: "row", onsubmit: (ev) => { ev.preventDefault(); find(ev.currentTarget.q.value).catch((e) => toast(e.message, true)); } }, field("Name, phone or id", "q"), h("button", { className: "btn primary searchbtn" }, "Search")), list),
    card("Register a patient", form([field("Full name", "name", { required: true }), h("div", { className: "row" }, field("Date of birth", "dob", { type: "date", required: true }), select("Gender", "gender", ["female", "male", "other", "undisclosed"])),
      h("div", { className: "row" }, field("Phone", "phone", { required: true, placeholder: "+91-…" }), field("Insurance id (optional)", "insurance_id")), h("label", {}, h("input", { type: "checkbox", name: "comm", checked: true }), "Agrees to receive reminders")], "Register patient", async (v, f) => {
      const p = await post("/patients", { name: v.name, dob: v.dob, gender: v.gender, phone: v.phone, insurance_id: v.insurance_id || null, consent: { treatment: true, communication: !!v.comm, ai_assistance: true } });
      toast(`Registered as ${p.id}`); f.reset(); find(p.id);
    }))));
  await find("");
}
async function rBook(p) {
  const found = h("div");
  show(`Book for ${p.name}`, p.id, card("", form([h("div", { className: "row" }, select("Department", "department", deptOptions()), field("Date", "date", { type: "date", value: today(), min: today() }))], "Find times", async (v) => {
    const items = (await get(`/slots/search?department=${v.department}&date=${v.date}&limit=24`)).items;
    found.replaceChildren(items.length ? times(items, async (x) => { const a = await post("/appointments", { slot_id: x.slot_id, patient_id: p.id, channel: "reception" }); toast(`Booked ${a.id}`); rDesk(); }) : empty("No free time on this day.", "calendar"));
  }), found));
}
async function rDesk() {
  const items = (await get("/appointments?status=booked")).items.sort((a, b) => a.slot_start < b.slot_start ? -1 : 1), days = new Map();
  for (const a of items) { const d = dayName(a.slot_start); days.set(d, [...(days.get(d) || []), a]); }
  show("Front desk", "Check patients in when they arrive.", stats([[items.filter((a) => isToday(a.slot_start)).length, "still expected today"], [items.length, "open appointments"], [new Set(items.map((a) => a.doctor_id)).size, "doctors with visits"]]),
    card("", items.length ? [...days].map(([d, l]) => [h("h3", { className: "group" }, d), h("div", { className: "list" }, l.map((a) => h("div", { className: "item" }, h("span", { className: "hour" }, clock(a.slot_start)), h("div", { className: "grow" }, h("b", {}, a.patient_id), h("span", { className: "muted" }, `${dept(a.department)}, ${doctorName(a.doctor_id)}`)),
      act("Check in", async () => { await post(`/appointments/${a.id}/checkin`); toast("Checked in"); rDesk(); }, isToday(a.slot_start) ? "primary" : ""), act("No-show", async () => { await post(`/appointments/${a.id}/no-show`); toast("Recorded"); rDesk(); }))))]) : empty("No open appointments.", "calendar")));
}

// ---------------------------------------------------------------- nurse
async function nWaiting() {
  const [enc, tri] = await Promise.all([get("/encounters?status=waiting"), get("/triage-notes")]);
  const result = h("div"), open = tri.items.filter((t) => t.status === "suggested"), urgent = open.filter((t) => t.urgency === "emergency"), longest = Math.max(0, ...enc.items.map((e) => mins(e.checked_in_at)));
  const calls = [...new Set(urgent.map((t) => t.patient_id))].map((id) => { const all = urgent.filter((t) => t.patient_id === id); return { id, all, at: all[0].at, flags: [...new Set(all.flatMap((t) => t.red_flags))] }; }); // one box for each patient
  show("Waiting room", "Who is waiting, for how long, and who cannot wait.", calls.map((c) => h("div", { className: "alertbox", role: "alert" }, icon("pulse"), h("div", {}, h("b", {}, "Emergency sign: " + c.flags.map(nice).join(", ")), h("br"), `Patient ${c.id}, ${when(c.at)}${c.all.length > 1 ? `, reported ${c.all.length} times` : ""}`), act("I am on it", async () => { for (const t of c.all) await post(`/triage-notes/${t.id}/decision`, { accept: true }); nWaiting(); }, "primary"))),
    stats([[enc.items.length, "waiting now"], [span(longest), "longest wait", longest > 60], [calls.length, calls.length === 1 ? "patient with an emergency sign" : "patients with emergency signs", calls.length > 0], [open.length, "suggestions to decide"]]),
    h("div", { className: "cols" }, card("Waiting patients", enc.items.length ? h("div", { className: "list" }, enc.items.map((e) => h("div", { className: "item" }, waited(e.checked_in_at), h("div", { className: "grow" }, h("b", {}, e.patient_id), h("span", { className: "muted" }, dept(e.department))), act("Take vitals", () => nVitals(e))))) : empty("Nobody is waiting.", "clock")),
      card("Triage assistant", form([h("div", { className: "row" }, field("Patient id", "patient_id", { required: true, value: enc.items[0]?.patient_id || "" }), field("Age", "age", { type: "number", min: 0, max: 120 })), h("label", {}, "Symptoms in the patient's words", h("textarea", { name: "symptoms", required: true, maxLength: 1500 }))], "Suggest urgency", async (v) => {
        const r = await post("/workflows/triage", { input: { patient_id: v.patient_id, symptoms: v.symptoms, ...(v.age ? { age: Number(v.age) } : {}) } }), d = r.data;
        result.replaceChildren(ai(r.reply + (d.reasons?.length ? "\n• " + d.reasons.join("\n• ") : ""), r.sources), h("p", { className: "acts" }, tag(d.urgency || r.status, URGENT[d.urgency] || "good"), dept(d.department)),
          d.triage_note_id ? h("div", { className: "acts" }, act("Accept", async () => { await post(`/triage-notes/${d.triage_note_id}/decision`, { accept: true }); toast("Accepted"); nWaiting(); }, "primary"), act("Reject", async () => { await post(`/triage-notes/${d.triage_note_id}/decision`, { accept: false }); toast("Rejected"); nWaiting(); })) : "");
      }), result)),
    card("Recent triage suggestions", rows(["When", "Patient", "Urgency", "Department", "Decision"], tri.items.slice(0, 10), (t) => [when(t.at), t.patient_id, tag(t.urgency, URGENT[t.urgency]), dept(t.department), tag(t.status)], "None yet.")));
}
function nVitals(e) {
  show("Vitals", `Patient ${e.patient_id}`, card("", form([h("div", { className: "row" }, field("Temperature °C", "temperature_c", { type: "number", step: "0.1", value: "36.8", required: true }), field("Pulse", "pulse", { type: "number", value: 78, required: true }), field("Systolic", "systolic", { type: "number", value: 122, required: true }), field("Diastolic", "diastolic", { type: "number", value: 78, required: true }), field("SpO₂ %", "spo2", { type: "number", value: 98, required: true }), field("Breaths per minute", "resp_rate", { type: "number", value: 16, required: true }))], "Save vitals", async (v) => {
    await post(`/encounters/${e.id}/vitals`, Object.fromEntries(Object.entries(v).map(([k, x]) => [k, Number(x)]))); toast("Vitals saved"); nWaiting();
  })));
}
async function nBeds() {
  const [occ, adm] = await Promise.all([get("/wards/occupancy"), get("/admissions")]), all = occ.total;
  const wards = occ.items.map((w) => [w.ward, `${w.name} (${w.free} free)`]), full = occ.items.filter((w) => w.occupied / w.beds >= .85);
  show("Beds and wards", "Every square is a bed.", stats([[`${Math.round(100 * all.occupied / (all.beds || 1))}%`, "occupied"], [all.occupied, "patients in beds"], [all.beds - all.occupied, "not occupied"], [full.length, "wards almost full", full.length > 0]]),
    card("", h("div", { className: "wards" }, occ.items.map((w) => h("div", { className: "ward " + (full.includes(w) ? "full" : "") }, h("div", { className: "wardhead" }, h("b", {}, w.name), h("span", { className: "muted" }, `${w.free} of ${w.beds} free`)),
      h("div", { className: "beds", role: "img", "aria-label": `${w.occupied} of ${w.beds} beds occupied` }, Array.from({ length: w.beds }, (_, i) => h("i", { className: i < w.occupied ? "on" : "" })))))), h("div", { className: "bedkey beds" }, h("span", {}, h("i", { className: "on" }), "Occupied"), h("span", {}, h("i"), "Not occupied"))),
    h("div", { className: "cols wide" }, h("section", { className: "card tall" }, h("h2", {}, "Current admissions"), rows(["Since", "Patient", "Ward and bed", "Doctor", ""], adm.items, (a) => [when(a.admitted_at), h("b", {}, a.patient_id), h("span", {}, cap(a.ward), h("br"), h("span", { className: "muted" }, a.bed_id)), doctorName(a.doctor_id), h("div", { className: "acts pair" }, act("Discharge", async () => { await post(`/admissions/${a.id}/discharge`); toast("Discharged. The bed is released and a summary is being drafted."); nBeds(); }), act("Cancel", async () => { await post(`/admissions/${a.id}/cancel`); toast("Admission cancelled"); nBeds(); }, "danger"))], "No open admissions.")),
      card("Admit a patient", form([field("Patient id", "patient_id", { required: true }), select("Doctor", "doctor_id", doctors.map((d) => [d.id, `${d.name}, ${dept(d.department)}`])), select("Ward", "ward", wards)], "Admit patient", async (v) => { const a = await post("/admissions", v); toast(`Admitted to bed ${a.bed_id}`); nBeds(); }))));
}

// ---------------------------------------------------------------- doctor
// reference ranges hold no patient data: the last copy keeps the doctor's screens working while the lab service is down
const labRanges = () => get("/lab/reference-ranges").then((r) => { localStorage.setItem("ranges", JSON.stringify(r)); return r; }).catch(() => JSON.parse(localStorage.getItem("ranges") || '{"items":[]}'));
async function dWork() {
  const [w, p, al, ap] = await Promise.all([get("/encounters?mine=true&status=waiting"), get("/encounters?mine=true&status=in_consultation"), get("/lab/alerts").catch(() => ({ items: [], down: true })), get("/approvals").catch(() => ({ items: [] }))]);
  const open = al.items.filter((a) => a.status !== "acknowledged" && (!session.doctor_id || a.doctor_id === session.doctor_id));
  const line = (e) => h("div", { className: "item" }, e.status === "waiting" ? waited(e.checked_in_at) : h("span", { className: "dot" }, icon("pulse")), h("div", { className: "grow" }, h("b", {}, e.patient_id), h("span", { className: "muted" }, `${VISIT[e.type] || nice(e.type)}, arrived ${when(e.checked_in_at)}`)), act(e.status === "waiting" ? "Start visit" : "Open record", async () => { if (e.status === "waiting") await post(`/encounters/${e.id}/start`); dEncounter(e.id); }, "primary"));
  show("My patients", w.items.length ? `${w.items.length} waiting for you.` : "Nobody is waiting for you.", al.down && h("div", { className: "alertbox", role: "alert" }, icon("flask"), h("div", {}, h("b", {}, "The lab service is not reachable"), h("br"), "Critical values cannot be shown here at the moment. Phone the lab for urgent results.")), open.map((a) => h("div", { className: "alertbox", role: "alert" }, icon("flask"), h("div", {}, h("b", {}, `Critical lab value: ${a.code}`), h("br"), `Patient ${a.patient_id}, order ${a.order_id}, ${when(a.detected_at)}`), act("Acknowledge", async () => { await post(`/lab/alerts/${a.id}/acknowledge`); toast("Acknowledged"); dWork(); }, "primary"))),
    stats([[w.items.length, "waiting"], [p.items.length, "in consultation"], [al.down ? "?" : open.length, "critical values open", al.down || open.length > 0], [ap.items.length, "AI drafts to approve"]]),
    h("div", { className: "cols" }, card("Waiting", w.items.length ? h("div", { className: "list" }, w.items.map(line)) : empty("The waiting list is empty.", "clock")), card("In consultation", p.items.length ? h("div", { className: "list" }, p.items.map(line)) : empty("No open consultation.", "people"))));
  timer = setInterval(() => { if (!document.hidden) dWork().catch(() => {}); }, 20000);
}
async function dEncounter(id) {
  const [r, ranges, stock] = await Promise.all([get("/encounters/" + id), labRanges(), get("/stock")]);
  const e = r.encounter, again = () => dEncounter(id), busy = h("div"), v = r.vitals.at(-1), live = e.status !== "closed";
  const note = (k, label) => form([h("input", { type: "hidden", name: "kind", value: k }), h("label", {}, label, h("textarea", { name: "text", required: true }))], "Save " + k, async (x) => { await post(`/encounters/${id}/notes`, x); again(); });
  show(`Patient ${e.patient_id}`, `${dept(e.department)}, ${nice(e.status)}`,
    r.allergies.length ? h("div", { className: "alertbox" }, icon("pill"), h("div", {}, h("b", {}, "Allergic to " + r.allergies.map(nice).join(", ")))) : h("p", {}, tag("no recorded allergies", "good")),
    h("div", { className: "cols lead" }, card("Record", v && h("div", { className: "vitals" }, [[v.temperature_c + " °C", "Temperature"], [v.pulse, "Pulse"], [`${v.systolic}/${v.diastolic}`, "Blood pressure"], [v.spo2 + "%", "SpO₂"], [v.resp_rate, "Breaths a minute"]].map(([a, b]) => h("div", {}, h("b", {}, a), h("span", {}, b)))),
      r.notes.map((n) => h("p", {}, h("b", {}, cap(n.kind)), h("br"), n.text, n.amended && " (amended)")),
      r.orders.map((o) => [h("p", { className: "acts" }, h("b", {}, "Lab order"), o.tests.join(", "), tag(o.status)), o.results?.length && labTable(o.results.map((x) => ({ ...(ranges.items.find((t) => t.code === x.code) || {}), ...x })))]),
      r.prescriptions.map((p) => h("p", {}, h("b", {}, "Prescription "), tag(p.status), p.items.map((i) => [h("br"), `${i.drug_name}: ${i.dose_mg} mg, ${i.times_per_day} a day for ${i.days} days`]))), r.summaries.map((s) => h("p", {}, h("b", {}, cap(s.kind) + " summary "), tag(s.status))), !v && !r.notes.length && empty("Nothing recorded yet.", "record")),
      h("div", {}, card("Summary", h("p", { className: "muted" }, "The assistant drafts a summary from this record. The patient sees it only after you approve it."), h("div", { className: "acts" }, act("Draft a summary", async () => { busy.replaceChildren(empty("Drafting…")); await post("/workflows/summary", { input: { encounter_id: id } }); approvals(); }, "primary"), live && act("Close the consultation", async () => { await post(`/encounters/${id}/close`); toast("Closed"); dWork(); })), busy),
        live && card("Notes", note("complaints", "What brings the patient in?"), h("br"), note("diagnosis", "Diagnosis"), h("br"), note("plan", "Plan")))),
    live && h("div", { className: "cols" }, card("Order lab tests", form([h("div", { className: "picks" }, ranges.items.map((t) => h("label", {}, h("input", { type: "checkbox", name: "t", value: t.code }), t.name)))], "Order tests", async (_, f) => { const tests = [...f.querySelectorAll("[name=t]:checked")].map((o) => o.value); if (!tests.length) throw new Error("Choose at least one test"); await post(`/encounters/${id}/orders`, { tests }); toast("Ordered"); again(); })),
      card("Prescribe", form([0, 1].map((n) => h("div", { className: "row dose" }, select(n ? "Second medicine (optional)" : "Medicine", "drug" + n, [...(n ? [["", "none"]] : []), ...stock.items.map((d) => [d.id, d.name])]), field("Dose mg", "dose" + n, { type: "number", min: 1, required: !n }), field("Per day", "times" + n, { type: "number", value: 2 }), field("Days", "days" + n, { type: "number", value: 5 }))), "Send to pharmacy", async (x) => {
        if (x.drug1 && !x.dose1) throw new Error("Enter the dose of the second medicine"); const items = [0, 1].filter((n) => x["drug" + n]).map((n) => ({ drug_id: x["drug" + n], dose_mg: +x["dose" + n], times_per_day: +x["times" + n], days: +x["days" + n], quantity: x["times" + n] * x["days" + n] }));
        await post("/prescriptions", { encounter_id: id, items }); toast("Prescription sent"); again();
      }))));
}
async function approvals() {
  const items = (await get("/approvals")).items, admin = session.role === "administrator", norm = session.role === "doctor" ? (await labRanges()).items : [];
  const one = (a) => {
    const p = a.payload || {}, edit = p.text ? h("textarea", { rows: Math.min(12, 1 + p.text.split("\n").reduce((n, l) => n + 1 + Math.floor(l.length / 135), 0)), className: "draft" }, p.text) : null, why = h("input", { placeholder: "Reason (needed to reject)" });
    const boxes = p.statements?.map((s) => h("input", { value: s.text, className: "draft", "aria-label": "Statement from " + s.source }));
    const decide = (approve) => async () => {
      const b = { approve, reason: why.value || null };
      if (approve && edit) b.text = edit.value;
      if (approve && boxes) b.statements = p.statements.map((s, i) => ({ text: boxes[i].value, source: s.source })).filter((s) => s.text.trim());
      const r = await post(`/approvals/${a.id}/decision`, b); toast(`${nice(r.status)}${r.result?.chain?.claim_status ? ". Claim pre-check: " + nice(r.result.chain.claim_status) : ""}`); approvals();
    };
    return card(`${cap(a.kind)}${a.patient_id ? " for " + a.patient_id : ""}`, h("p", { className: "muted" }, `Drafted by the ${nice(a.agent).replaceAll("-", " ")} agent, ${when(a.created_at)} `, a.escalated && tag("escalated", "warn")), p.results && labTable(p.results.map((x) => ({ ...(norm.find((t) => t.code === x.code || t.name === x.name) || {}), ...x }))),
      edit && h("label", {}, "Text for the patient (you can edit it)", edit), boxes && h("div", {}, boxes.map((b, i) => h("label", {}, "Source " + p.statements[i].source, b))), p.findings && h("ul", {}, p.findings.map((f) => h("li", {}, f.message))), h("label", {}, "Comment", why), h("div", { className: "acts" }, act("Approve", decide(true), "primary"), act("Reject", decide(false), "danger")));
  };
  show("Approvals", "AI drafts wait here. Nothing takes effect without a person.", admin ? card("", rows(["Since", "Agent", "Kind", "Needs", ""], items, (a) => [when(a.created_at), cap(a.agent), cap(a.kind), cap(a.role), a.escalated && tag("escalated", "warn")], "Nothing is waiting.")) : items.length ? items.map(one) : card("", empty("Nothing is waiting for you.", "check")));
}

// ---------------------------------------------------------------- laboratory, pharmacy, billing
async function lOrders() {
  const items = (await get("/lab/orders")).items, ranges = (await get("/lab/reference-ranges")).items, work = h("div"), n = (s) => items.filter((o) => o.status === s).length, at = { ordered: 1, resulted: 3 };
  const enter = (o) => { work.replaceChildren(card(`Results for ${o.patient_id}`, h("p", { className: "muted" }, "Order " + o.id), form([h("div", { className: "row" }, o.tests.map((c) => { const t = ranges.find((r) => r.code === c); return field(`${t.name} (${t.unit}, normal ${t.low} to ${t.high})`, c, { type: "number", step: "any", required: true }); }))], "Validate and release to the doctor", async (v) => {
    const r = await post(`/lab/orders/${o.id}/results`, { results: Object.entries(v).map(([code, value]) => ({ code, value: Number(value) })) });
    const crit = r.results.filter((x) => x.flag.startsWith("critical")); toast(crit.length ? `Critical value: ${crit.map((x) => x.name).join(", ")}. The doctor is being alerted.` : "Results saved", crit.length); lOrders();
  }))); work.scrollIntoView({ block: "center" }); work.querySelector("input").focus(); };
  show("Lab orders", "Collect samples and enter results.", stats([[n("ordered"), "waiting for a sample"], [items.length - n("ordered") - n("resulted"), "sample in the lab"], [n("resulted"), "results released"]]), work,
    card("", rows(["Patient", "Tests", "Ordered", "Progress", ""], [...items].sort((a, b) => (a.status === "resulted") - (b.status === "resulted")), (o) => [h("span", {}, h("b", {}, o.patient_id), h("br"), h("span", { className: "muted" }, o.id)), o.tests.map((c) => ranges.find((r) => r.code === c)?.name || c).join(", "), when(o.ordered_at),
      h("span", {}, h("span", { className: "stepname" }, cap(o.status)), h("span", { className: "steps", "aria-hidden": "true" }, [1, 2, 3].map((k) => h("i", { className: k <= (at[o.status] || 2) ? "on" : "" })))), o.status !== "resulted" && h("div", { className: "acts" }, o.status === "ordered" && act("Sample taken", async () => { await post(`/lab/orders/${o.id}/sample`); lOrders(); }), act("Enter results", async () => enter(o), "primary"))], "No orders.")));
}
async function phQueue() {
  const items = (await get("/pharmacy/queue")).items;
  const one = (q) => {
    const why = h("input", {}), w = q.warnings || [];
    return card(`Patient ${q.patient_id}`, h("p", { className: "acts" }, tag(q.status), h("span", { className: "muted" }, q.prescription_id)), h("div", { className: "list" }, q.items.map((i) => h("div", { className: "item" }, h("span", { className: "dot" }, icon("pill")), h("div", { className: "grow" }, h("b", {}, i.drug_name), h("span", { className: "muted" }, `${i.dose_mg} mg, ${i.times_per_day} a day for ${i.days} days, ${i.quantity} in total`))))), h("br"),
      w.map((x) => h("div", { className: "alertbox" }, icon("pill"), h("div", {}, h("b", {}, `${cap(x.severity)} ${nice(x.type)}: `), x.message, x.citation && h("p", { className: "src" }, `“${x.citation}” (${x.source})`)))), !w.length && h("p", {}, q.warnings ? tag("no safety warnings", "good") : tag("not checked yet", "warn")),
      q.status === "pending" && h("div", {}, w.length ? h("label", {}, "Reason to dispense despite the warnings", why) : null, h("div", { className: "acts" }, act("Run safety check", async () => { const r = await post("/workflows/prescription-check", { input: { prescription_id: q.prescription_id } }); toast(r.reply); phQueue(); }), act("Approve", async () => { await post(`/pharmacy/queue/${q.prescription_id}/verify`, { approve: true, reason: why.value || null }); phQueue(); }, "primary"), act("Return to doctor", async () => { await post(`/pharmacy/queue/${q.prescription_id}/verify`, { approve: false, reason: why.value || "Returned to the doctor" }); phQueue(); }, "danger"))),
      q.status === "verified" && act("Dispense", async () => { await post("/dispense", { prescription_id: q.prescription_id }); toast("Dispensed, stock updated"); phQueue(); }, "primary"));
  };
  show("Prescriptions", "The safety assistant warns, the pharmacist decides.", stats([[items.filter((q) => q.status === "pending").length, "to check"], [items.filter((q) => q.status === "verified").length, "ready to dispense"], [items.filter((q) => q.warnings?.length).length, "with safety warnings", items.some((q) => q.warnings?.length)]]), items.length ? h("div", { className: "cols" }, items.slice(0, 20).map(one)) : card("", empty("The queue is empty.", "pill")));
}
async function phStock() {
  const items = (await get("/stock")).items, low = items.filter((d) => d.stock <= d.reorder_level);
  show("Stock", "The line on each bar is the reorder level.", stats([[items.length, "medicines"], [low.length, "at or below the reorder level", low.length > 0]]), card("", rows(["Medicine", "Category", "In stock", "Level", ""], [...low, ...items.filter((d) => !low.includes(d))], (d) => {
    const top = Math.max(d.stock, d.reorder_level * 3) || 1, b = h("div", { className: "level " + (low.includes(d) ? "low" : ""), role: "img", "aria-label": `${d.stock} in stock, reorder at ${d.reorder_level}` }, h("i", { style: `width:${100 * d.stock / top}%` }), h("u", { style: `left:${100 * d.reorder_level / top}%` }));
    return [h("b", {}, d.name), cap(d.category), String(d.stock), b, low.includes(d) ? act("Restock 500", async () => { await post(`/stock/${d.id}/restock`, { quantity: 500 }); phStock(); }, "primary") : ""];
  }, "No medicines.")));
}
async function bInvoices() {
  const items = (await get("/invoices")).items, claims = (await get("/claims")).items, out = h("div");
  const docs = ["invoice", "prescription", "insurance_card", "discharge_summary", "lab_reports", "pre_authorisation"];
  show("Billing", "Invoices, payments and claim pre-checks.", stats([[inr(items.reduce((n, i) => n + Number(i.balance), 0)), "still to be paid"], [items.filter((i) => i.balance > 0).length, "open invoices"], [claims.length, "claims"], [claims.filter((c) => c.findings.length).length, "claims with findings"]]), h("div", { className: "cols" }, card("Create an invoice", form([field("Patient id", "patient_id", { required: true }), select("Type", "type", [["opd", "Outpatient"], ["ipd", "Inpatient"]])], "Create from open charges", async (v) => { const i = await post("/invoices", v); toast(`Invoice ${i.id}: ${inr(i.total)}`); bInvoices(); })),
    card("Claim pre-check", form([select("Invoice", "invoice_id", items.map((i) => [i.id, `${i.id} · ${i.patient_id} · ${inr(i.total)}`])), h("div", { className: "picks" }, docs.map((d) => h("label", {}, h("input", { type: "checkbox", name: "doc", value: d, checked: d === "invoice" }), cap(d)))), field("Diagnosis codes (ICD-10, comma separated)", "codes")], "Check the claim", async (v, f) => {
      const r = await post("/workflows/claim-precheck", { input: { invoice_id: v.invoice_id, documents: [...f.querySelectorAll("[name=doc]:checked")].map((x) => x.value), diagnosis_codes: v.codes.split(",").map((x) => x.trim()).filter(Boolean) } });
      out.replaceChildren(h("p", {}, tag(r.data.claim_status, r.data.claim_status === "ready" ? "good" : "warn"), r.approval_id && " Waiting for approval on the Approvals page."), ai(r.reply, r.sources), h("ul", {}, (r.data.findings || []).map((x) => h("li", {}, `${x.rule}: ${x.message}`))));
    }), out)),
    card("Invoices", rows(["Invoice", "Patient", "Total", "Balance", "Status", ""], items, (i) => [i.id, i.patient_id, inr(i.total), inr(i.balance), tag(i.status, i.status === "paid" ? "good" : ""), i.balance > 0 && act("Record payment", async () => { await post(`/invoices/${i.id}/payments`, { amount: i.balance.toFixed(2), method: "upi" }); toast("Payment recorded"); bInvoices(); })], "No invoices yet.")),
    card("Claims", rows(["Claim", "Invoice", "Status", "Findings"], claims, (c) => [c.id, c.invoice_id, tag(c.status), String(c.findings.length)], "No claims yet.")));
}

// ---------------------------------------------------------------- administration and operations
async function aBrief() {
  const out = h("div");
  show("Operations brief", "Occupancy, waiting, no-shows and stock. Every figure names its source.", card("", act("Prepare today's brief", async () => {
    out.replaceChildren(empty("Collecting figures…"));
    const r = await post("/workflows/operations-brief"), d = r.data;
    out.replaceChildren(h("br"), ...(d.warnings || []).map((w) => h("div", { className: "alertbox" }, icon("pulse"), h("div", {}, h("b", {}, w.message), h("p", {}, w.recommendation)))), h("div", { className: "figures" }, (d.figures || []).map((f) => h("div", {}, h("b", {}, f.value), h("span", {}, nice(f.label)), h("small", {}, f.source)))), ai(nice(r.reply), null, "Advisory only. A person decides."));
  }, "primary"), out));
}
async function oAgents() {
  const items = (await get("/agents")).items;
  show("Agents", `${items.filter((a) => a.available).length} of ${items.length} answer. Found live through their A2A agent cards.`, h("div", { className: "agents" }, items.map((a) => h("section", { className: "card" }, h("div", { className: "agenthead" }, h("span", { className: "face" }, icon("agent")), h("b", {}, cap(a.name.replaceAll("-", " "))), tag(a.available ? "available" : "not reachable", a.available ? "good" : "crit")), h("p", {}, a.description), h("div", {}, a.skills.map((s) => tag(s)))))));
}
async function oQueues() {
  const [q, al] = await Promise.all([get("/ops/queues"), get("/platform-alerts")]), detail = h("div");
  const look = async (c) => { const r = (await get("/ops/dead-letters/" + c)).items; detail.replaceChildren(card(`Dead letters of ${c}`, rows(["Event", "Type", "Reason", "When"], r, (m) => [m.event_id, m.event_type || "unknown", m.reason, when(m.enqueued_at)], "None."), r.length ? act("Replay valid, discard malformed", async () => { const x = await post(`/ops/dead-letters/${c}/replay`); toast(`Replayed ${x.replayed}, discarded ${x.discarded}`); detail.replaceChildren(); setTimeout(oQueues, 1500); }, "primary") : "")); };
  show("Queues and alerts", "Live state of every consumer.", stats([[q.items.reduce((n, x) => n + x.active, 0), "messages waiting"], [q.items.reduce((n, x) => n + x.dead_letter, 0), "dead letters", q.items.some((x) => x.dead_letter)], [al.items.filter((a) => a.condition === "Fired").length, "alerts fired"]]), h("div", { className: "cols" }, card("Consumers", rows(["Consumer", "Waiting", "Oldest", "Dead letters", ""], q.items, (x) => [x.subscription, String(x.active), Math.round(x.oldest_age_ms / 1000) + " s", tag(String(x.dead_letter), x.dead_letter ? "crit" : "good"), act("Inspect", () => look(x.subscription))], "Messaging is off.")),
    card("Platform alerts", rows(["When", "Alert", "Severity", "State"], al.items, (a) => [when(a.received_at), a.rule, tag(a.severity, /[01]/.test(a.severity) ? "crit" : "warn"), tag(a.condition)], "No alerts."))), detail);
}
async function oBoards() {
  const list = (await get("/ops/dashboards")).items, saved = oBoards.state ||= { id: list[0].id, hours: 24, service: "*" }, grid = h("div", { className: "grid" });
  let turn = 0; // answers can arrive in another order than the questions; only the last one is shown
  const load = async () => {
    const mine = ++turn, id = saved.id;
    delete $("view").dataset.loaded;
    grid.replaceChildren(empty("Loading…"));
    const d = await get(`/ops/dashboards/${id}?hours=${saved.hours}&service=${encodeURIComponent(saved.service)}`);
    if (mine !== turn) return;
    grid.replaceChildren(...d.panels.map(panel));
    $("view").dataset.loaded = id;
  };
  const pick = (label, key, opts) => { const l = select(label, key, opts, String(saved[key])); l.querySelector("select").onchange = (e) => { saved[key] = e.target.value; load().catch((x) => toast(x.message, true)); }; return l; };
  const roles = ["gateway", "identity-service", "patient-service", "doctor-service", "appointment-service", "emr-service", "lab-service", "pharmacy-service", "billing-service", "bed-service", "notification-service", "agent-orchestrator", "concierge-agent", "triage-agent", "clinical-docs-agent", "lab-results-agent", "pharmacy-safety-agent", "billing-insurance-agent", "operations-agent"];
  const tabs = h("div", { className: "tabs" }, list.map((d) => h("button", { type: "button", "data-id": d.id, "aria-pressed": String(d.id === saved.id), onclick: (e) => { for (const x of tabs.children) x.setAttribute("aria-pressed", String(x === e.currentTarget)); saved.id = d.id; load().catch((x) => toast(x.message, true)); } }, d.title)));
  show("Dashboards", "Live telemetry, with the same queries as the Azure Workbooks.", tabs, h("div", { className: "row filters" }, pick("Time range", "hours", [["1", "Last hour"], ["4", "Last 4 hours"], ["24", "Last 24 hours"], ["168", "Last 7 days"]]), pick("Service", "service", [["*", "All services"], ...roles.map((r) => [r, r])]), act("Refresh", load)), grid);
  await load();
}

// ---------------------------------------------------------------- shell
const MENU = {
  patient: [["Concierge", pConcierge], ["My appointments", pAppointments], ["My record", pRecords], ["My bills", pBills], ["Messages", inbox]],
  receptionist: [["Front desk", rDesk], ["Patients", rPatients]],
  nurse: [["Waiting room", nWaiting], ["Beds and wards", nBeds]],
  doctor: [["My patients", dWork], ["Approvals", approvals], ["Messages", inbox]],
  lab_technician: [["Lab orders", lOrders]],
  pharmacist: [["Prescriptions", phQueue], ["Stock", phStock], ["Messages", inbox]],
  billing_officer: [["Billing", bInvoices], ["Approvals", approvals], ["Messages", inbox]],
  administrator: [["Operations brief", aBrief], ["Dashboards", oBoards], ["Approvals", approvals], ["Agents", oAgents]],
  sre: [["Dashboards", oBoards], ["Queues and alerts", oQueues], ["Agents", oAgents]],
};
const DEMO = [["patient1", "Patient", "people"], ["receptionist1", "Receptionist", "desk"], ["nurse1", "Nurse", "bed"], ["doctor4", "Doctor", "pulse"], ["labtech1", "Lab technician", "flask"], ["pharmacist1", "Pharmacist", "pill"], ["billing1", "Billing officer", "bill"], ["admin1", "Administrator", "chart"], ["sre1", "Operations", "queue"]];

function login() {
  const user = h("input", { name: "username", autocomplete: "username", required: true }), pass = h("input", { name: "password", type: "password", autocomplete: "current-password", required: true });
  const sign = async (v) => { session = await api("POST", "/auth/login", v); sessionStorage.setItem("session", JSON.stringify(session)); chatLog = []; await start(); };
  const roles = h("div", { className: "roles" }, DEMO.map(([u, t, i]) => h("button", { className: "role", type: "button", onclick: (e) => { for (const x of roles.children) x.removeAttribute("aria-pressed"); e.currentTarget.setAttribute("aria-pressed", "true"); user.value = u; pass.focus(); } }, icon(i), h("span", {}, h("b", {}, t), h("small", {}, u)))));
  $("app").replaceChildren(h("div", { className: "login" },
    h("section", { className: "hello" }, h("div", { className: "logo" }, icon("cross"), "CityCare"), h("h1", {}, "Every step of a hospital visit, in one place."),
      h("ol", { className: "path" }, [["chat", "Book", "Say what you need. The assistant finds a time."], ["pulse", "Triage", "Urgent patients are seen first."], ["flask", "Lab", "A critical value reaches the doctor within a minute."], ["pill", "Medicine", "Allergies are checked before anything is dispensed."], ["bill", "Bill", "Every line explained in plain words."]].map(([i, t, d]) => h("li", {}, icon(i), h("span", {}, h("b", {}, t), d))))),
    h("section", { className: "signin" }, h("h2", {}, "Sign in"), h("p", { className: "sub" }, "Choose who you are today, then enter the demo password."), roles,
      form([h("div", { className: "row" }, h("label", {}, "User name", user), h("label", {}, "Password", pass))], "Sign in", sign))));
}
async function start() {
  clearInterval(timer);
  if (!session) return login();
  const menu = MENU[session.role] || [], nav = h("nav", { "aria-label": "Main" }), view = h("main", { id: "view" });
  const go = async (b, fn) => { for (const x of nav.children) x.removeAttribute("aria-current"); b.setAttribute("aria-current", "page"); clearInterval(timer); try { await fn(); } catch (e) { show("Not available", e.message); } };
  nav.append(...menu.map(([t, fn]) => { const b = h("button", { "data-view": t }, icon(ICON_OF[t]), h("span", {}, t)); b.onclick = () => go(b, fn); return b; }));
  const out = h("button", { className: "signout", onclick: () => { session = null; sessionStorage.clear(); start(); } }, icon("out"), h("span", {}, "Sign out"));
  const who = h("div", { className: "who" }, h("span", { className: "avatar", "aria-hidden": "true" }, session.username[0].toUpperCase()), h("span", {}, h("b", {}, session.username), h("small", {}, cap(session.role))));
  $("app").replaceChildren(h("div", { className: "layout" }, h("aside", {}, h("div", { className: "rail" }, h("div", { className: "logo" }, icon("cross"), "CityCare"), nav, who, out)), view));
  if (session.role !== "lab_technician" && session.role !== "sre") [departments, doctors] = await Promise.all([get("/departments").then((r) => r.items), get("/doctors").then((r) => r.items)]).catch(() => [[], []]);
  if (nav.firstChild) nav.firstChild.click();
}
start();
