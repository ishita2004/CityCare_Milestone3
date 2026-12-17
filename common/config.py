"""Configuration loader: environment only (Key Vault references resolve to env vars in Container Apps)."""
import os

from common.errors import AppError


def env(key: str, default: str | None = None) -> str:
    value = os.environ.get(key) or default
    if value is None:
        raise AppError("CONFIG_ERROR", f"missing configuration: {key}")
    return value


def env_int(key: str, default: int) -> int:
    return int(os.environ.get(key) or default)


def env_float(key: str, default: float) -> float:
    return float(os.environ.get(key) or default)


def env_bool(key: str, default: bool = False) -> bool:
    raw = os.environ.get(key)
    return default if not raw else raw.lower() in ("1", "true", "yes", "on")


def service_url(name: str) -> str:
    """Internal base URL, e.g. LAB_URL. Default: http://lab-service:8000 (compose)."""
    host = "agent-orchestrator" if name == "orchestrator" else f"{name}-service"
    return env(f"{name.upper().replace('-', '_')}_URL", f"http://{host}:8000").rstrip("/")
