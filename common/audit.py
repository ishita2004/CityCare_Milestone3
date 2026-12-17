"""Audit record for every read or write of restricted data: who, what, when, why, from where."""
import datetime as dt
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from common import context
from common.auth import User
from common.config import env
from common.db import AuditLog
from common.logging import log
from common.pseudo import patient_ref


def after_hours(now: dt.datetime | None = None) -> bool:
    local = (now or dt.datetime.now(dt.UTC)).astimezone(ZoneInfo(env("HOSPITAL_TZ", "Asia/Kolkata")))
    return not 7 <= local.hour < 21


def audit(s: AsyncSession, user: User, action: str, resource: str, resource_id: str, patient_id: str | None = None,
          purpose: str = "care") -> None:
    """Adds the row to the caller's transaction (the route commits) and emits the pseudonymised audit event."""
    s.add(AuditLog(subject=user.sub, role=user.role, action=action, resource=resource, resource_id=str(resource_id),
                   patient_id=patient_id, purpose=purpose, source_ip=context.client_ip.get()[:64],
                   correlation_id=context.correlation_id.get()))
    log("audit.access", audit=True, action=action, resource=resource, resource_id=str(resource_id),
        patient_ref=patient_ref(patient_id), purpose=purpose, user_role=user.role, after_hours=after_hours(),
        subject="patient" if user.role == "patient" else user.sub)  # staff are accountable by name of account, patients stay pseudonymous
