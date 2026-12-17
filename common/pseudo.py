"""Keyed-hash patient reference: telemetry can follow a case without exposing the identity."""
import hashlib
import hmac

from common.config import env


def patient_ref(patient_id: str | None) -> str | None:
    if not patient_id:
        return None
    key = env("PATIENT_REF_HMAC_KEY", "local-dev-only")
    return "p_" + hmac.new(key.encode(), patient_id.encode(), hashlib.sha256).hexdigest()[:12]
