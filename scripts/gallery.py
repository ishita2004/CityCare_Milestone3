"""Writes docs/screenshots/README.md with every picture that exists:  python scripts/gallery.py"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1] / "docs/screenshots"
TITLES = {"work-1-chat-asks-for-confirmation": "The concierge asks before it books", "work-2-chat-booked": "Booked after the yes", "work-3-chat-answer-with-source": "Answer with its source", "work-4-chat-refusal-and-emergency": "No diagnosis, and emergency advice at once",
          "work-5-operations-brief": "Operations brief with figures and sources", "work-6-nurse-emergency-sign": "The nurse sees the emergency sign",
          "work-7-patient-record": "A doctor works on one patient record", "work-8-choose-a-time": "Reception chooses a time", "work-9-phone": "The front desk on a phone"}


def part(title: str, files: list[pathlib.Path]) -> str:
    return f"## {title}\n\n" + "\n\n".join(f"### {TITLES.get(f.stem, f.stem.replace('-', ' ').capitalize())}\n\n![{f.stem}]({f.relative_to(ROOT).as_posix()})" for f in files) + "\n" if files else ""


app = sorted((ROOT / "app").glob("*.png"))
doc = "# Screenshots\n\nThe web app and dashboards are pictures of the running system on Azure. The administrator pictures come from the same app on a local computer, because the last release with the corrected menu could not be published. The terminal pictures show the real output of a command; the full text is beside each picture.\n\n"
doc += part("Steps from the terminal", sorted((ROOT / "steps").glob("*.png")))
doc += "\n" + part("People at work", [f for f in app if f.stem.startswith("work-")])
doc += "\n" + part("Web app, every screen", [f for f in app if not f.stem.startswith(("work-", "dashboard-"))])
doc += "\n" + part("Dashboards with live telemetry", [f for f in app if f.stem.startswith("dashboard-")])
(ROOT / "README.md").write_text(doc, encoding="utf-8", newline="\n")
print(len(app) + len(list((ROOT / "steps").glob("*.png"))), "pictures")
