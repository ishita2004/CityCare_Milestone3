// 200 people book at the same time for 10 minutes (section 10.1). Run by scripts/load_test.sh.
import http from "k6/http";
import { check, sleep } from "k6";
import { Counter, Rate, Trend } from "k6/metrics";
import { SharedArray } from "k6/data";

const tokens = new SharedArray("tokens", () => JSON.parse(open("/work/tokens.json")));
const BASE = __ENV.BASE, DEPS = ["dermatology", "cardiology", "ent", "general_medicine", "neurology", "orthopaedics", "paediatrics"];
const booking = new Trend("booking_ms", true), search = new Trend("search_ms", true);
const ok = new Rate("booking_no_5xx"), booked = new Counter("booked"), taken = new Counter("slot_taken");
const vus = Number(__ENV.VUS || 200), minutes = Number(__ENV.MINUTES || 10);

export const options = {
  scenarios: { book: { executor: "ramping-vus", startVUs: 0, stages: [{ duration: "1m", target: vus }, { duration: `${minutes}m`, target: vus }, { duration: "20s", target: 0 }], gracefulStop: "20s" } },
  thresholds: { booking_ms: ["p(95)<800"], booking_no_5xx: ["rate>0.99"], http_req_failed: ["rate<0.02"] },
  summaryTrendStats: ["avg", "med", "p(90)", "p(95)", "p(99)", "max"],
};
http.setResponseCallback(http.expectedStatuses({ min: 200, max: 299 }, 409));

export default function () {
  const p = { headers: { authorization: `Bearer ${tokens[(__VU - 1) % tokens.length]}`, "content-type": "application/json" }, timeout: "30s" };
  const day = new Date(Date.now() + 198e5 + (1 + Math.floor(Math.random() * 10)) * 864e5).toISOString().slice(0, 10);
  const s = http.get(`${BASE}/v1/slots/search?department=${DEPS[Math.floor(Math.random() * DEPS.length)]}&date=${day}&limit=40`, { ...p, tags: { name: "search" } });
  search.add(s.timings.duration);
  sleep(2 + Math.random() * 3);
  const items = s.status === 200 ? s.json("items") : [];
  if (!items.length) return;
  const slot = items[Math.floor(Math.random() * items.length)];
  const b = http.post(`${BASE}/v1/appointments`, JSON.stringify({ slot_id: slot.slot_id, channel: "portal" }), { ...p, tags: { name: "book" } });
  booking.add(b.timings.duration);
  ok.add(b.status > 0 && b.status < 500);
  check(b, { "booked or already taken": (r) => r.status === 201 || r.status === 409 });
  sleep(2 + Math.random() * 3);
  if (b.status === 201) {
    booked.add(1);
    http.post(`${BASE}/v1/appointments/${b.json("id")}/cancel`, "{}", { ...p, tags: { name: "cancel" } }); // keeps slots available for 10 minutes
  } else if (b.status === 409) taken.add(1);
  sleep(1 + Math.random() * 2);
}
export function handleSummary(d) { return { "/work/summary.json": JSON.stringify(d, null, 1), stdout: "" }; }
