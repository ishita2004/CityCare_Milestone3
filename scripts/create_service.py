"""Create a service from the template (Phase 3, step 4), or refresh the generated files of an existing one.

    python scripts/create_service.py radiology "Radiology Service"
    python scripts/create_service.py --refresh       rewrites Dockerfiles and migration runners of all services
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
T = ROOT / "scripts/template"
EXTRA = {
    "billing": "COPY services/billing/requirements.txt extra.txt\nRUN pip install -r extra.txt\n",
}


def write(path: pathlib.Path, text: str, keep: bool = False) -> None:
    if keep and path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def make(name: str, title: str) -> None:
    d = ROOT / "services" / name
    fill = lambda s: s.replace("__NAME__", name).replace("__TITLE__", title).replace("__DIR__", f"services/{name}")  # noqa: E731
    docker = fill((T / "Dockerfile").read_text()).replace("__EXTRA__", EXTRA.get(name, ""))
    if name == "gateway":  # no database; needs the dashboards and the event topology
        docker = docker.replace(f"COPY services/{name}/migrations service/migrations\n",
                                "COPY monitoring/dashboards.json monitoring/dashboards.json\n"
                                "COPY events/topology.json events/topology.json\n"
                                "ENV DASHBOARD_FILE=/srv/monitoring/dashboards.json TOPOLOGY_FILE=/srv/events/topology.json\n")
    else:
        write(d / "migrations/env.py", (T / "env.py").read_text())
        write(d / "migrations/script.py.mako", (T / "script.py.mako").read_text())
        (d / "migrations/versions").mkdir(parents=True, exist_ok=True)
    write(d / "Dockerfile", docker)
    write(d / "app/__init__.py", "", keep=True)
    write(d / "app/main.py", fill((T / "main.py").read_text()), keep=True)
    health = (T / "test_health.py").read_text()
    if name == "gateway":  # the gateway answers 401 before it reveals whether a route exists
        health = health.replace('client.get("/v1/nope")', 'client.get("/nope")')
    write(d / "tests/test_health.py", health)
    write(d / "README.md", f"# {title}\n\nSee the repository README for how to run and test a service.\n", keep=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--refresh"]:
        for p in sorted((ROOT / "services").iterdir()):
            if p.is_dir():
                make(p.name, p.name.replace("_", " ").title())
    elif len(sys.argv) == 3 and sys.argv[1].isidentifier():
        make(sys.argv[1], sys.argv[2])
        print(f"services/{sys.argv[1]} created. Next: python scripts/migrations.py {sys.argv[1]} \"initial\"")
    else:
        sys.exit(__doc__)
