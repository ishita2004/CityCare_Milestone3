"""Runs one command and saves its real output as text and as an image for the documents.

    python scripts/evidence.py <name> "<title>" -- <command ...>
The image shows exactly what the command printed. Long output is shortened in the middle and the picture says so.
"""
import html
import os
import pathlib
import re
import subprocess
import sys

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/screenshots/steps"


def clean(t: str) -> str:
    t = re.sub(r"\x1b\[[0-9;]*m", "", t)
    t = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<id>", t)  # subscription and tenant ids
    return re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "<email>", t)


def render(name: str, title: str, command: str, text: str, limit: int = 46) -> None:
    lines = [x[:190] for x in clean(text).strip().splitlines() if not x.startswith("WARNING: The behavior")]
    if len(lines) > limit:
        lines = [*lines[:limit - 12], f"   … {len(lines) - limit} lines left out of the picture …", *lines[-12:]]
    body = html.escape("\n".join(lines))
    body = re.sub(r"\b(PASS|Succeeded|Running|passed)\b", r"<b class=g>\1</b>", body)
    body = re.sub(r"\b(FAIL|Failed|failed)\b", r"<b class=r>\1</b>", body)
    page_html = f"""<meta charset=utf-8><style>body{{margin:0;background:#f4f6f8;padding:22px;font:15px 'Segoe UI'}}h1{{font-size:19px;margin:0 0 12px;color:#12262b}}
    pre{{background:#12262b;color:#e4edee;padding:18px;border-radius:8px;font:13px/1.5 Consolas,monospace;white-space:pre-wrap;word-break:break-word;margin:0}}.c{{color:#8fd3cf}}.g{{color:#7fdc9a}}.r{{color:#ff9d8f}}</style>
    <h1>{html.escape(title)}</h1><pre><span class=c>$ {html.escape(command)}</span>\n\n{body}</pre>"""
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.txt").write_text(f"$ {command}\n\n{clean(text)}", encoding="utf-8", newline="\n")
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1280, "height": 400})
        pg.set_content(page_html)
        pg.screenshot(path=OUT / f"{name}.png", full_page=True)
        b.close()
    print("saved", name)


if __name__ == "__main__":
    i = sys.argv.index("--")
    name, title, cmd = sys.argv[1], sys.argv[2], " ".join(sys.argv[i + 1:])
    r = subprocess.run(["bash", "-c", cmd] if os.name != "nt" else [r"C:\Program Files\Git\bin\bash.exe", "-c", cmd], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    shown = "\n".join(x for x in (r.stdout + r.stderr).splitlines() if not x.startswith('{"ts"'))
    render(name, title, cmd, shown)
    sys.exit(r.returncode)
