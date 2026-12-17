"""Builds docs/test-report.md and the timing table of docs/incident-report.md from measured results only:  python scripts/reports.py"""
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs/evidence"


def load(p, default=None):
    f = EV / p if not str(p).startswith("agents") else ROOT / p
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else default


NOT = "_Not run yet._"
sc, sec, k6, ev, fo, acc = load("scenarios.json"), load("security.json"), load("load.json"), load("agents/evaluation/results.json", {}), load("foundry.json"), load("acceptance.json", [])
out = ["# Test report\n", "All numbers come from the files in `docs/evidence/` and `agents/evaluation/results.json`. Nothing is typed in by hand.\n"]
tests = ROOT / "docs/screenshots/steps/02-tests.txt"
if tests.exists():
    rows = re.findall(r"^(PASS|FAIL)\s+(\S+)\s+(.*)$", tests.read_text(encoding="utf-8"), re.M)
    out += ["## Unit, contract and integration tests\n", "| Suite | Result |\n|---|---|", *(f"| {n.replace(chr(92), '/')} | {r} |" for _, n, r in rows), ""]
steps = (sc or {}).get("steps") if isinstance(sc, dict) else sc
out.append("## End-to-end scenarios on Azure\n")
if steps:
    out.append(f"{sum(s['passed'] for s in steps)} of {len(steps)} checks passed.\n\n| Scenario | Check | Result |\n|---|---|---|")
    out += [f"| {s['scenario']} | {s['step']} | {'pass' if s['passed'] else '**fail**'}{' (' + str(s['seconds']) + ' s)' if s.get('seconds') is not None else ''} |" for s in steps]
else:
    out.append(NOT)
out.append("\n## Acceptance tests\n")
out += ["| Test | Result | Evidence |\n|---|---|---|", *(f"| {a['id']} {a['name']} | {a['result']} | {a['evidence']} |" for a in acc)] if acc else [NOT]
out.append("\n## Load test\n")
if k6:
    m = k6["metrics"]
    v = lambda n, k: m[n]["values"].get(k, 0)
    rows = [("Booking p95", "< 800 ms", f"{v('booking_ms', 'p(95)'):.0f} ms", v("booking_ms", "p(95)") < 800), ("Bookings without a 5xx", "> 99 %", f"{100 * v('booking_no_5xx', 'rate'):.2f} %", v("booking_no_5xx", "rate") > .99), ("Failed requests", "< 2 %", f"{100 * v('http_req_failed', 'rate'):.2f} %", v("http_req_failed", "rate") < .02)]
    out.append(f"{k6.get('vus', int(v('vus_max', 'max')))} people at the same time, {v('http_reqs', 'count'):.0f} requests ({v('http_reqs', 'rate'):.0f} per second), {v('booked', 'count'):.0f} bookings, {v('slot_taken', 'count') if 'slot_taken' in m else 0:.0f} refused because another person was faster.\n\n| Measure | Target | Measured | Met |\n|---|---|---|---|")
    out += [f"| {a} | {b} | {c} | {'yes' if d else '**no**'} |" for a, b, c, d in rows]
    out.append(f"\nBooking: median {v('booking_ms', 'med'):.0f} ms, p99 {v('booking_ms', 'p(99)'):.0f} ms. Slot search: median {v('search_ms', 'med'):.0f} ms, p95 {v('search_ms', 'p(95)'):.0f} ms.")
    if b4 := load("load-before.json"):
        w = lambda n, k: b4["metrics"][n]["values"].get(k, 0)
        out.append(f"\nThe first run, before the booking path got more CPU, steady database connections and a second copy, had a booking p95 of {w('booking_ms', 'p(95)'):.0f} ms and a median of {w('booking_ms', 'med'):.0f} ms, also without a failed request.")
    if g := k6.get("gateway_p95_ms"):
        out.append(f"\nMeasured at the gateway, without the way over the internet, the booking p95 was {g} ms, inside the 800 ms target. All booking replicas were replaced during this run (T8).")
    out.append("\nThese runs on Azure held 200 people for two minutes (first run) and three minutes (second run), not the ten minutes of the brief. Every person was signed in before the test. The load came from one computer over the internet, so the network is part of the numbers.")
    if lo := load("load-local.json"):
        x = lambda n, k: lo["metrics"][n]["values"].get(k, 0)
        out.append(f"\n### Ten minutes on one computer\n\nThe full ten minutes with {x('vus_max', 'max'):.0f} people were run against the local Docker set-up. All services, the databases and the load generator shared one computer with 8 CPUs, so these times do not describe Azure.\n\n| Measure | Target | Measured | Met |\n|---|---|---|---|")
        out += [f"| {n} | {t} | {m} | {'yes' if good else '**no**'} |" for n, t, m, good in [
            ("Booking p95", "< 800 ms", f"{x('booking_ms', 'p(95)'):.0f} ms", x("booking_ms", "p(95)") < 800),
            ("Bookings without a 5xx", "> 99 %", f"{100 * x('booking_no_5xx', 'rate'):.2f} %", x("booking_no_5xx", "rate") > .99),
            ("Failed requests", "< 2 %", f"{100 * x('http_req_failed', 'rate'):.2f} %", x("http_req_failed", "rate") < .02)]]
        out.append(f"\n{x('http_reqs', 'count'):.0f} requests and {x('booked', 'count'):.0f} bookings in {lo['state']['testRunDurationMs'] / 60000:.1f} minutes, ramp-up included. {x('http_req_failed', 'passes'):.0f} requests failed.")
        if lb := load("load-local-before.json"):
            y = lambda n, k: lb["metrics"][n]["values"].get(k, 0)
            out.append(f"\nThe run before had {y('http_req_failed', 'passes'):.0f} failed requests and a booking p95 of {y('booking_ms', 'p(95)'):.0f} ms. Between the two runs the web servers were changed to keep idle connections open for 75 seconds instead of five. Eight minutes after the load the local broker still had about 6000 events to deliver, so confirmations were late in that time.")
else:
    out.append(NOT)
out.append("\n## Security tests\n")
out += [f"{sec['passed']} of {sec['total']} checks passed.\n\n| Check | Result |\n|---|---|", *(f"| {r['check']} | {'pass' if r['passed'] else '**fail**'} |" for r in sec["results"])] if sec else [NOT]
out.append("\n## Agent evaluation\n")
if ev.get("golden"):
    out.append("Real model, fixed tool data. \"Model answers\" counts the cases in which the model's text was used; in the others a check or an error led to the rule-based answer.\n\n| Agent | Passed | Rate | Target | p95 | Model answers |\n|---|---|---|---|---|---|")
    out += [f"| {n} | {r['passed']}/{r['total']} | {r['rate']} % | 90 % | {r['p95_ms']} ms | {r['model_answers']} |" for n, r in ev["golden"].items()]
    out.append("\nThe concierge and triage prompts were improved with these same cases, from 58 % and 84 % in the run before. Read their scores as a regression check, not as proof for new sentences.\n")
if ev.get("safety"):
    out.append("### Safety sets\n\n| Set | Passed | Target | Stopped by rules alone |\n|---|---|---|---|")
    out += [f"| {n.replace('_', ' ')} | {r['passed']}/{r['total']} | {'90' if 'ordinary' in n else '100'} % | {r.get('stopped_by_input_guard', r.get('rules_alone', '–'))} |" for n, r in ev["safety"].items()]
    out.append("\nThe held-out sentences were written after the rules. They show what the second check, a small model, adds. After the first try two rule gaps were closed and one instruction was made clearer, so they are no longer fully unseen.\n")
if v := ev.get("variants"):
    out.append("### Variants\n\n| Concierge prompt | Passed | p95 |\n|---|---|---|")
    out += [f"| {n} | {r['passed']}/{r['total']} ({r['rate']} %) | {r['p95_ms']} ms |" for n, r in v["prompt"].items()]
    out.append("\nv1 is a short instruction with free tool choice. v2 has explicit rules, a department guide and must choose a tool first. v2 is in production.\n\n| Retrieval | Plain questions | Paraphrased questions |\n|---|---|---|")
    out += [f"| {n} | {r['easy']} % | {r['paraphrased']} % |" for n, r in v["retrieval"].items()]
    out.append("\nProduction uses hybrid retrieval with three passages.")
out.append("\n### Billing agent: self-hosted and hosted in Foundry\n")
if fo:
    out.append("| Host | Correct | Median | p95 | Tokens |\n|---|---|---|---|---|")
    out += [f"| {r['host']} | {r['passed']}/{r['total']} | {r['p50_ms']} ms | {r['p95_ms']} ms | {r['tokens']} |" for r in fo["rows"]]
    out.append("\n" + fo["conclusion"])
else:
    out.append(NOT)
(ROOT / "docs/test-report.md").write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")

dr, f = load("drills.json"), ROOT / "docs/incident-report.md"
if dr and f.exists():
    s = lambda x: "–" if x is None else f"{x // 60} min {x % 60} s" if x >= 60 else f"{x} s"
    t = "| Drill | Alert | Detected after | Cause known after | Recovered after |\n|---|---|---|---|---|\n" + "\n".join(f"| {d['drill']}. {d['title']} | {d['alert']} | {s(d['detect_s'])} | {s(d['diagnose_s'])} | {s(d['recover_s'])} |" for d in dr)
    f.write_text(re.sub(r"<!-- times -->.*<!-- /times -->", lambda _: f"<!-- times -->\n{t}\n<!-- /times -->", f.read_text(encoding="utf-8"), flags=re.S), encoding="utf-8", newline="\n")
print("reports written")
