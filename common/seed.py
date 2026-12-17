"""Loads the synthetic data set. Each service seeds only its own tables, once, when they are empty."""
import json
import os
import pathlib

from sqlalchemy import func, select

ROOT = pathlib.Path(os.environ.get("SYNTHETIC_DIR") or pathlib.Path(__file__).resolve().parents[1] / "data/synthetic")


def load(name: str) -> list[dict]:
    return json.loads((ROOT / f"{name}.json").read_text(encoding="utf-8"))


async def is_empty(s, model) -> bool:
    return not await s.scalar(select(func.count()).select_from(model))
