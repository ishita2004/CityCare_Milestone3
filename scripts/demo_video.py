"""Records the narrated demo video from the running local platform: python scripts/demo_video.py --out <file.mp4>

Every screen is the real app. Needs Windows (its built-in voice) and: pip install playwright imageio-ffmpeg
The lab service is really stopped and started during the recording.
"""
import argparse
import base64
import datetime as dt
import json
import os
import pathlib
import subprocess
import tempfile
import time
import wave

import httpx
import imageio_ffmpeg
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASE, PW = "http://localhost:8088", os.environ.get("SEED_PASSWORD", "SmartHosp#2026")
SIZE = {"width": 1440, "height": 900}
OVERLAY = """(() => { const add = () => { if (document.getElementById('vcap')) return;
 const s = document.createElement('style'); s.textContent = `#vcap{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);max-width:1120px;background:rgba(8,20,16,.93);color:#fff;font:600 20px/1.4 Segoe UI,sans-serif;padding:13px 24px;border-radius:12px;z-index:99999;text-align:center}#vcap:empty{display:none}
 #vcard{position:fixed;inset:0;background:#103a2e;color:#fff;z-index:99998;display:none;font-family:Segoe UI,sans-serif;padding:70px 110px;overflow:hidden}#vcard h1{font-size:50px;margin:0 0 22px;color:#c6f3d4}#vcard p,#vcard li{font-size:25px;line-height:1.6}#vcard img{position:absolute;left:0;top:64px;width:1440px}#vcard .src{color:#fff!important;margin:0;position:absolute;top:0;left:0;right:0;background:#8a4b00;padding:15px;text-align:center;font-size:21px;font-weight:600;z-index:2}`;
 document.head.append(s); for (const id of ['vcard','vcap']) { const d = document.createElement('div'); d.id = id; document.body.append(d); } document.getElementById('vcap').textContent = sessionStorage.getItem('vcap') || ''; };
 document.body ? add() : addEventListener('DOMContentLoaded', add); })()"""


class Api:
    def __init__(self):
        self.c, self.s = httpx.Client(base_url=BASE + "/v1", timeout=60), {}

    def session(self, u):
        while u not in self.s:
            r = self.c.post("/auth/login", json={"username": u, "password": PW})
            if r.status_code == 429:
                time.sleep(2)
                continue
            self.s[u] = r.raise_for_status().json()
        return self.s[u]

    def __call__(self, u, m, p, b=None, ok=True):
        r = self.c.request(m, p, json=b, headers={"authorization": "Bearer " + self.session(u)["access_token"]})
        if ok:
            r.raise_for_status()
        return r.json()

    def wait(self, fn, limit=90):
        end = time.time() + limit
        while time.time() < end:
            if v := fn():
                return v
            time.sleep(1)
        raise SystemExit("the platform did not answer in time")


class Film:
    """One page, one voice. say() shows the caption while the voice reads it."""

    def __init__(self, page, start, tmp, api):
        self.p, self.t0, self.tmp, self.api, self.audio = page, start, tmp, api, []

    def say(self, text, do=None, pause=0.5):
        f = self.tmp / f"{len(self.audio)}.wav"
        q = text.replace("'", "''")
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", f"Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.SelectVoice('Microsoft Zira Desktop'); $s.Rate=0; $s.SetOutputToWaveFile('{f}'); $s.Speak('{q}'); $s.Dispose()"], check=True)
        with wave.open(str(f)) as w:
            length = w.getnframes() / w.getframerate()
        self.p.evaluate("t => { sessionStorage.setItem('vcap', t); document.getElementById('vcap').textContent = t }", text)
        at = time.time()
        self.audio.append((f, at - self.t0))
        if do:
            do()
        self.p.wait_for_timeout(int(max(0.2, length + pause - (time.time() - at)) * 1000))

    def card(self, html):
        self.p.evaluate("h => { const c = document.getElementById('vcard'); c.innerHTML = h; c.style.display = h ? 'block' : 'none' }", html)

    def as_(self, user, view=None):
        s = json.dumps(self.api.session(user))
        self.p.evaluate("s => sessionStorage.setItem('session', s)", s)
        self.p.reload()
        self.p.wait_for_selector("nav button")
        if view:
            self.view(view)
        self.p.wait_for_load_state("networkidle")

    def view(self, name):
        self.p.locator("nav button", has_text=name).click()
        self.p.wait_for_load_state("networkidle")
        self.p.wait_for_timeout(500)

    def click(self, where):
        where.scroll_into_view_if_needed()
        where.hover()
        self.p.wait_for_timeout(350)
        where.click()
        self.p.wait_for_timeout(900)

    def chat(self, text):
        self.p.locator("[name=message]").press_sequentially(text, delay=28)
        self.p.keyboard.press("Enter")
        self.p.wait_for_selector(".msg.wait")
        self.p.wait_for_selector(".msg.wait", state="detached", timeout=90000)


def person(api, name, dob):
    return api("receptionist1", "POST", "/patients", {"name": name, "gender": "female", "dob": dob, "phone": f"+91-90000-{time.time() % 1e5:05.0f}", "insurance_id": "INS-DEMO-1001",
                                                      "consent": {"treatment": True, "communication": True, "ai_assistance": True}})["id"]


def encounter(api, pid):
    return api.wait(lambda: next((e["id"] for e in api("nurse1", "GET", f"/encounters?patient_id={pid}")["items"]), None))


def prepare(api):
    """Two made-up patients: one waits for the doctor, one is in a bed and ready to go home."""
    stamp = time.strftime("%H%M%S")
    walk = person(api, f"Demo Walkin {stamp}", "1990-04-12")
    for plus in range(8):
        day = (dt.datetime.now(dt.UTC) + dt.timedelta(hours=5.5, days=plus)).date().isoformat()
        slot = next((s for s in api("receptionist1", "GET", f"/slots/search?department=dermatology&date={day}&limit=40")["items"]), None)
        if slot:
            break
    a = api("receptionist1", "POST", "/appointments", {"slot_id": slot["slot_id"], "patient_id": walk, "channel": "reception"})
    api("receptionist1", "POST", f"/appointments/{a['id']}/checkin")
    doctor = f"doctor{int(slot['doctor_id'].split('-')[1])}"
    e = encounter(api, walk)
    api("nurse1", "POST", f"/encounters/{e}/vitals", {"temperature_c": 37.1, "pulse": 82, "systolic": 124, "diastolic": 80, "spo2": 98, "resp_rate": 16})
    api("nurse1", "POST", f"/patients/{walk}/allergies", {"allergen": "penicillin", "severity": "severe"})
    bed = person(api, f"Demo Inpatient {stamp}", "1971-02-03")
    api("nurse1", "POST", "/admissions", {"patient_id": bed, "doctor_id": slot["doctor_id"], "ward": "general"})
    b = encounter(api, bed)
    api("nurse1", "POST", f"/encounters/{b}/vitals", {"temperature_c": 37.0, "pulse": 80, "systolic": 126, "diastolic": 80, "spo2": 97, "resp_rate": 16})
    for k, t in (("diagnosis", "Skin infection of the left leg, improving on treatment"), ("plan", "Follow-up visit in one week")):
        api(doctor, "POST", f"/encounters/{b}/notes", {"kind": k, "text": t})
    for u in ("patient8", "patient9", "labtech1", "pharmacist1", "billing1", "admin1", "sre1"):
        api.session(u)
    return walk, e, bed, b, doctor


def compose(*a):
    subprocess.run(["docker", "compose", *a, "lab-service"], cwd=ROOT, check=True, capture_output=True)


def picture(name):
    return "data:image/png;base64," + base64.b64encode((ROOT / "docs/screenshots/app" / name).read_bytes()).decode()


def film(f, api, walk, enc, bed, bed_enc, doctor):
    p = f.p
    item = lambda text: p.locator(".item", has_text=text)
    box = lambda text: p.locator("section.card", has_text=text)
    f.card("<h1>Smart Hospital Platform</h1><p>Milestone 3: microservices, AI agents, monitoring and observability</p><p>All patients in this video are made up. Recorded on the local set-up.</p>")
    f.say("Welcome. This is the Smart Hospital Platform, built for Milestone 3. All patients are made up.")
    f.card("<h1>How it is built</h1><ul><li>Ten services, each with its own database, behind one gateway</li><li>Events through Service Bus, with an outbox and dead-letter queues</li><li>Seven AI agents and an orchestrator: LangGraph, MCP tools, A2A</li><li>People approve every clinical text</li><li>Traces, metrics, logs, six dashboards and twelve alert rules</li></ul>")
    f.say("Ten services, each with its own database, work together through events. Seven agents help the staff, and people approve every clinical text.")
    f.say("In this recording the agents answer from their rules, because no language model is connected locally.")
    f.card("")
    f.say("Each person signs in with their own role, and sees only what that role may see.")
    # 1
    f.as_("patient8", "Concierge")
    f.say("Scenario one. A patient books a visit by chat.", lambda: f.chat("I need a skin doctor tomorrow afternoon"))
    f.say("The assistant offers free times. The patient picks the first one.", lambda: f.chat("1"))
    f.say("Nothing is booked yet. It asks for a clear yes.", lambda: f.chat("yes"))
    f.say("Now the visit is booked, with a reference.")
    f.say("Questions about the hospital are answered from the knowledge base.", lambda: f.chat("What are the visiting hours in intensive care?"))
    f.say("The assistant never gives a diagnosis.", lambda: f.chat("What disease do I have? My skin is red"))
    f.say("Emergency signs are found by fixed rules, and the nursing team is alerted at once.", lambda: f.chat("I have crushing chest pain"), 1.5)
    f.say("The confirmation and the reminder were created by an event.", lambda: f.view("Messages"))
    # nurse
    f.as_("nurse1", "Waiting room")
    f.say("The nurse sees the emergency sign at the top of the waiting room.", pause=1)
    # 2
    f.as_(doctor, "My patients")
    f.say("Scenario two. A patient with a penicillin allergy has checked in. The doctor starts the visit.", lambda: f.click(item(walk).get_by_role("button")))
    f.say("The allergy is shown first, then the vital signs the nurse recorded.")

    def note():
        a = p.locator("form", has_text="What brings the patient in?")
        a.locator("textarea").press_sequentially("Itchy rash on the left arm for three days", delay=22)
        f.click(a.get_by_role("button"))
    f.say("The doctor writes a note.", note)

    def order():
        c = box("Order lab tests").last
        c.locator("input[value=K]").check()
        f.click(c.get_by_role("button", name="Order tests"))
    f.say("Then orders a potassium test. The order goes to the lab as an event.", order)

    def prescribe():
        c = box("Send to pharmacy").last
        c.locator("[name=drug0]").select_option(label="Amoxicillin 500 mg")
        c.locator("[name=dose0]").fill("500")
        c.locator("[name=times0]").fill("3")
        f.click(c.get_by_role("button", name="Send to pharmacy"))
    f.say("To test the safety check, the doctor prescribes amoxicillin, which is a penicillin.", prescribe)
    api.wait(lambda: next((q for q in api("pharmacist1", "GET", "/pharmacy/queue")["items"] if q["patient_id"] == walk and q["warnings"]), None))
    f.as_("pharmacist1", "Prescriptions")
    rx = box("Patient " + walk)
    rx.scroll_into_view_if_needed()
    f.say("The pharmacy agent has already checked it. It warns about the allergy and names its source.", pause=1)
    f.say("Without a reason the pharmacist cannot approve.", lambda: f.click(rx.get_by_role("button", name="Approve")), 1)
    f.say("The pharmacist sends it back to the doctor. The agent warns, a person decides.", lambda: f.click(rx.get_by_role("button", name="Return to doctor")), 1)
    # 3
    api.wait(lambda: any(o["patient_id"] == walk for o in api("labtech1", "GET", "/lab/orders")["items"]))
    f.as_("labtech1", "Lab orders")
    row = p.locator("tr", has_text=walk)

    def result():
        f.click(row.get_by_role("button", name="Enter results"))
        p.locator("input[name=K]").press_sequentially("7.2", delay=120)
        f.click(p.get_by_role("button", name="Validate and release"))
    f.say("Scenario three. The lab enters a dangerously high potassium value.", result, 1)
    api.wait(lambda: any(a["patient_id"] == walk for a in api(doctor, "GET", "/lab/alerts")["items"]))
    f.as_(doctor, "My patients")
    f.say("Seconds later the doctor sees the critical value, and acknowledges it.", lambda: f.click(p.locator(".alertbox", has_text=walk).get_by_role("button")), 1)
    api.wait(lambda: any(x.get("patient_id") == walk for x in api(doctor, "GET", "/approvals")["items"]))
    f.view("Approvals")
    d = box("for " + walk).first
    d.scroll_into_view_if_needed()
    f.say("The lab agent drafted an explanation for the patient. It is sent only after the doctor approves.", pause=1)
    f.say("The doctor reads it, and approves.", lambda: f.click(d.get_by_role("button", name="Approve")), 1)
    # 4
    f.as_("nurse1", "Beds and wards")
    f.say("Scenario four. Every square is a bed. One patient is ready to go home.")
    f.say("The nurse records the discharge, and the bed is released.", lambda: f.click(p.locator("tr", has_text=bed).get_by_role("button", name="Discharge")), 1)
    api.wait(lambda: any(x["kind"] == "summary" and x["payload"].get("encounter_id") == bed_enc for x in api(doctor, "GET", "/approvals")["items"]), 120)
    f.as_(doctor, "Approvals")
    d = box("for " + bed).first
    d.scroll_into_view_if_needed()
    f.say("The discharge made an agent draft the summary. Every sentence names the record it came from.", pause=1)
    f.say("The doctor approves. This starts the invoice and the insurance check.", lambda: f.click(d.get_by_role("button", name="Approve")), 1.5)
    f.as_("billing1", "Billing")
    f.say("Billing finds the new invoice, and a claim check that lists what is still missing.", lambda: p.locator("h2", has_text="Claims").scroll_into_view_if_needed(), 1.5)
    # 5
    f.as_("admin1", "Operations brief")
    f.say("Scenario five. The administrator asks for today's brief.", lambda: (f.click(p.get_by_role("button", name="Prepare today")), p.wait_for_selector("#view .figures", timeout=90000)))
    f.say("Beds, waiting times and stock on one page. Every figure names its source.", pause=1.5)
    f.card("<h1>Live fault</h1><p>The lab service is stopped now, for real:</p><p><code>docker compose stop lab-service</code></p>")
    try:
        f.say("Now a live fault. We stop the lab service.", lambda: compose("stop"))
        f.card("")
        f.as_("labtech1")
        f.say("The lab screen is not available.", pause=1)
        f.as_("patient9", "My appointments")

        def book():
            f.click(p.get_by_role("button", name="Find times"))
            f.click(p.locator(".times button, .doc button").first)
        f.say("But patients can still book. The fault stays inside one service.", book, 1.5)
        f.as_(doctor, "My patients")
        f.say("The doctor is told that the lab cannot be reached, and can go on working.", pause=1)
        f.click(item(walk).get_by_role("button"))
        f.say("A new test can still be ordered.", order, 1)
        api.wait(lambda: any(x["subscription"] == "lab-service" and x["active"] for x in api("sre1", "GET", "/ops/queues")["items"]))
        f.as_("sre1", "Queues and alerts")
        f.say("The order waits safely in the queue of the lab service.", pause=1.5)
        f.card("<h1>Repair</h1><p>Following the runbook, the lab service is started again:</p><p><code>docker compose start lab-service</code></p>")
        f.say("We follow the runbook, and start the service again.", lambda: compose("start"))
    finally:
        compose("start")
    api.wait(lambda: any(o["patient_id"] == walk and o["status"] == "ordered" for o in (api("labtech1", "GET", "/lab/orders", ok=False).get("items") or [])), 120)
    f.as_("labtech1", "Lab orders")
    f.card("")
    p.locator("tr", has_text=walk).first.scroll_into_view_if_needed()
    f.say("The lab is back, and the waiting order has arrived. Nothing was lost.", pause=1.5)
    # dashboards
    for n, (img, text) in enumerate([("dashboard-platform.png", "The dashboards need Azure. These pictures were taken there on 17 December, before the resource group was deleted. First, platform health. The red mark is honest: booking speed missed its target."),
                                     ("dashboard-api.png", "Performance of every operation."), ("dashboard-clinical.png", "Clinical operations: bookings, occupancy and critical alerts."), ("dashboard-messaging.png", "Queues, dead letters and event latency."),
                                     ("dashboard-agents.png", "Agents: runs, safety blocks, approvals, tokens and cost."), ("dashboard-security.png", "Security: failed sign-ins, and access to patient records."), ("operations-queues-and-alerts.png", "And the alerts that fired on Azure: seven of the twelve types.")]):
        f.card(f"<div class='src'>Picture from Azure, 17 December 2026 (not live) &nbsp; {n + 1} of 7</div><img src='{picture(img)}'>")
        f.say(text, lambda: p.evaluate("() => { const i = document.querySelector('#vcard img'); i.animate([{top:'64px'},{top:Math.min(64, 800-i.clientHeight)+'px'}], {duration:6000, delay:900, fill:'forwards'}) }"), 1.5 if n == 0 else 3)
    f.card("<h1>Results, and what is open</h1><ul><li>261 automated tests pass</li><li>On Azure, all 37 scenario checks passed before the deletion</li><li>Ten-minute local load test with 200 users: no failed request</li><li>Open: booking p95 above 800 ms, incident drills 1, 3 and 4, five alert types, and a new Azure deployment</li></ul>")
    f.say("To sum up: 261 tests pass, and on Azure all 37 scenario checks passed. The open items are listed here, and in the backlog. Thank you for watching.", pause=2)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    out = pathlib.Path(ap.parse_args().out).resolve()
    api = Api()
    ready = prepare(api)
    with tempfile.TemporaryDirectory() as d, sync_playwright() as pw:
        tmp = pathlib.Path(d)
        b = pw.chromium.launch()
        ctx = b.new_context(viewport=SIZE, record_video_dir=str(tmp), record_video_size=SIZE, bypass_csp=True)
        ctx.add_init_script(OVERLAY)
        start = time.time()
        page = ctx.new_page()
        page.goto(BASE)
        f = Film(page, start, tmp, api)
        try:
            film(f, api, *ready)
        except Exception:
            page.screenshot(path=str(out.with_suffix(".error.png")))
            raise
        ctx.close()
        video = page.video.path()
        b.close()
        args = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(video)]
        for w, _ in f.audio:
            args += ["-i", str(w)]
        mix = ";".join(f"[{n}:a]adelay={int(t * 1000)}:all=1[a{n}]" for n, (_, t) in enumerate(f.audio, 1))
        mix += ";" + "".join(f"[a{n}]" for n in range(1, len(f.audio) + 1)) + f"amix=inputs={len(f.audio)}:normalize=0:dropout_transition=0[a]"
        subprocess.run([*args, "-filter_complex", mix, "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-crf", "24", "-preset", "medium", "-pix_fmt", "yuv420p", "-r", "25", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)], check=True)
    print(f"{out} {out.stat().st_size / 1e6:.1f} MB, {len(f.audio)} captions")


if __name__ == "__main__":
    main()
