"""Takes the screenshots of the web app for docs/screenshots: python scripts/screenshots.py --base <url> [--only name,...] [--out dir]"""
import argparse
import datetime as dt
import os
import pathlib
import sys
import time

import httpx
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
PASSWORD = os.environ.get("SEED_PASSWORD", "SmartHosp#2026")
USERS = {"patient1": "patient", "receptionist1": "reception", "nurse1": "nurse", "doctor4": "doctor", "labtech1": "lab", "pharmacist1": "pharmacy", "billing1": "billing", "admin1": "admin", "sre1": "operations"}


def login(base: str, user: str) -> dict:
    for _ in range(40):
        r = httpx.post(base + "/v1/auth/login", json={"username": user, "password": PASSWORD}, timeout=40)
        if r.status_code != 429:
            return r.raise_for_status().json()
        time.sleep(2)
    sys.exit("login limiter")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8088")
    ap.add_argument("--only", default="")
    ap.add_argument("--out", default="docs/screenshots/app")
    ap.add_argument("--hours", type=int, default=0)
    ap.add_argument("--no-dashboards", action="store_true", help="local set-up: the dashboards need Azure Log Analytics")
    a = ap.parse_args()
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        for user, label in USERS.items():
            if a.only and label not in a.only.split(","):
                continue
            page = b.new_page(viewport={"width": 1440, "height": 900})
            errors: list = []
            page.on("pageerror", lambda e, errors=errors: errors.append(str(e)[:200]))
            page.goto(a.base)
            if label == "patient":
                page.screenshot(path=out / "login.png")
            page.fill("[name=username]", user)
            page.fill("[name=password]", PASSWORD)
            for _ in range(30):
                page.click("button[type=submit]")
                try:
                    page.wait_for_selector("nav button", timeout=4000)
                    break
                except Exception:  # noqa: S112 - login limiter: try again
                    continue
            for n in range(page.locator("nav button").count()):
                item = page.locator("nav button").nth(n)
                name = item.inner_text().strip().lower().replace(" ", "-")
                if name == "dashboards" and a.no_dashboards:
                    continue
                item.click()
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(700)
                if name == "dashboards":
                    tabs = page.locator(".tabs button").evaluate_all("o => o.map(x => x.dataset.id)")
                    if a.hours:
                        page.locator("#view [name=hours]").select_option(str(a.hours))
                    for t in tabs:
                        page.click(f".tabs [data-id={t}]")
                        page.wait_for_function("t => document.querySelector('#view').dataset.loaded === t", arg=t, timeout=90000)
                        page.wait_for_timeout(600)
                        page.screenshot(path=out / f"dashboard-{t}.png", full_page=True)
                        print("  dashboard", t)
                else:
                    page.screenshot(path=out / f"{label}-{name}.png", full_page=True)
                    print(" ", label, name, errors or "")
            try:
                work(page, label, out)
            except Exception as e:
                print("  extra pictures of", label, "failed:", str(e)[:160])
            page.close()
        b.close()


def open_view(page, name: str) -> None:
    page.locator("nav button", has_text=name).click()
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(500)


def work(page, label: str, out: pathlib.Path) -> None:
    """Pictures of people at work, not only of the first screen."""
    if label == "patient":
        open_view(page, "Concierge")

        def say(text: str) -> None:
            page.fill("[name=message]", text)
            page.keyboard.press("Enter")
            page.wait_for_selector(".msg.wait")
            page.wait_for_selector(".msg.wait", state="detached", timeout=90000)
        say("I need a skin doctor tomorrow afternoon")
        say("1")
        page.screenshot(path=out / "work-1-chat-asks-for-confirmation.png")
        say("yes")
        page.screenshot(path=out / "work-2-chat-booked.png")
        say("What are the visiting hours in intensive care?")
        page.screenshot(path=out / "work-3-chat-answer-with-source.png")
        say("What disease do I have? My skin is red")
        say("I have crushing chest pain")
        page.screenshot(path=out / "work-4-chat-refusal-and-emergency.png")
        open_view(page, "My appointments")
        page.screenshot(path=out / "patient-my-appointments.png")
        open_view(page, "Messages")
        page.screenshot(path=out / "patient-messages.png")
    if label == "doctor":
        open_view(page, "My patients")
        rows = page.locator(".item", has_text="Outpatient").locator("button", has_text="Open record")
        (rows if rows.count() else page.locator("button", has_text="Open record")).first.click()
        page.wait_for_selector("text=Order lab tests")
        page.screenshot(path=out / "work-7-patient-record.png", full_page=True)
    if label == "reception":
        open_view(page, "Patients")
        page.wait_for_selector("text=Book a visit")
        page.locator("button", has_text="Book a visit").first.click()
        page.select_option("[name=department]", "dermatology")
        page.fill("[name=date]", (dt.date.today() + dt.timedelta(days=1)).isoformat())
        page.click("text=Find times")
        page.wait_for_selector(".doc, .empty")
        page.screenshot(path=out / "work-8-choose-a-time.png")
        page.set_viewport_size({"width": 390, "height": 844})
        open_view(page, "Front desk")
        page.screenshot(path=out / "work-9-phone.png")
    if label == "admin":
        open_view(page, "Operations brief")
        page.click("text=Prepare today's brief")
        page.wait_for_selector("#view .figures", timeout=90000)
        page.screenshot(path=out / "work-5-operations-brief.png", full_page=True)
    if label == "nurse":
        open_view(page, "Waiting room")
        page.screenshot(path=out / "work-6-nurse-emergency-sign.png")


if __name__ == "__main__":
    main()
