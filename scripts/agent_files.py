"""Writes the Dockerfile and README of every agent:  python scripts/agent_files.py"""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
HEAD = """# Build context is the repository root: docker build -f agents/{d}/Dockerfile .
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONPATH=/srv:/srv/agents
RUN useradd --uid 10001 --no-create-home app
WORKDIR /srv
COPY common/requirements.txt common/requirements.txt
RUN pip install -r common/requirements.txt
COPY agents/requirements.txt agents/requirements.txt
RUN pip install -r agents/requirements.txt
COPY common common
COPY data/knowledge data/knowledge
COPY agents/base agents/base
COPY agents/guardrails agents/guardrails
COPY agents/rag agents/rag
"""
TAIL = """USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=4s --start-period=30s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health', timeout=3)"]
CMD ["uvicorn", "{mod}", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header", "--timeout-keep-alive", "75"]
"""
for p in sorted((ROOT / "agents").glob("*/main.py")):
    d = p.parent.name
    (p.parent / "Dockerfile").write_text(HEAD.format(d=d) + f"COPY agents/{d} agents/{d}\n" + TAIL.format(mod=f"{d}.main:app"), newline="\n")
    cls = next(n for n in ast.parse(p.read_text(encoding="utf-8")).body if isinstance(n, ast.ClassDef) and any(getattr(b, "id", "") == "Agent" for b in n.bases))
    a = {t.targets[0].id: ast.literal_eval(t.value) for t in cls.body if isinstance(t, ast.Assign)}
    doc = ast.get_docstring(ast.parse(p.read_text(encoding="utf-8")))
    rows = "\n".join(f"| `{t}` | {s}-service |" for t, s in a["tools"].items())
    (p.parent / "README.md").write_text(f"""# {a['title']}

{doc}

| | |
|---|---|
| A2A endpoint | `POST /a2a` (JSON-RPC `message/send`), card at `/.well-known/agent-card.json` |
| Skills | {', '.join(f'`{s}`' for s in a['skills'])} |
| Who may call it | {', '.join(a['roles'])}, and the system role for event-triggered work |

## MCP tools it may use

| Tool | Served by |
|---|---|
{rows}

Any other tool is refused by the allow-list in `base/agent.py`. Every tool call uses the caller's own token.

## Run and test

```
docker compose up -d {a['name']}-agent
python scripts/test.py agents
```

Without a model (`AOAI_ENDPOINT` not set, or the model is down) the agent falls back to its deterministic path.
""", encoding="utf-8", newline="\n")
o = ROOT / "agents/orchestrator"
(o / "Dockerfile").write_text(HEAD.format(d="orchestrator") + "COPY agents/orchestrator/migrations service/migrations\nCOPY agents/orchestrator/app service/app\nWORKDIR /srv/service\n" + TAIL.format(mod="app.main:app"), newline="\n")
print("agent Dockerfiles and READMEs written")
