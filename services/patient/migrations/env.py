"""Alembic environment: the models live in app.main, the runner is shared."""
from app import main as _models  # noqa: F401 - registers the tables
from common.migrate import run_env

run_env()
