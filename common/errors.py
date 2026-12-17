"""Error taxonomy (section 7.9): one typed exception, one wire format."""

# code -> (http status, retryable)
TAXONOMY: dict[str, tuple[int, bool]] = {
    "DEP_TIMEOUT": (504, True),
    "DEP_UNAVAILABLE": (503, True),
    "DB_ERROR": (503, True),
    "DB_CONFLICT": (409, False),
    "EVENT_PUBLISH_FAILED": (503, True),
    "EVENT_DEAD_LETTER": (500, True),
    "AUTH_INVALID": (401, False),
    "AUTH_FORBIDDEN": (403, False),
    "VALIDATION_ERROR": (422, False),
    "NOT_FOUND": (404, False),
    "RATE_LIMITED": (429, True),
    "PAYLOAD_TOO_LARGE": (413, False),
    "LLM_RATE_LIMIT": (503, True),
    "LLM_TIMEOUT": (504, True),
    "LLM_ERROR": (502, False),
    "GUARDRAIL_BLOCKED": (400, False),
    "APPROVAL_EXPIRED": (410, False),
    "CONFIG_ERROR": (500, False),
    "INTERNAL_ERROR": (500, False),
}


class AppError(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message

    @property
    def status(self) -> int:
        return TAXONOMY.get(self.code, (500, False))[0]

    @property
    def retryable(self) -> bool:
        return TAXONOMY.get(self.code, (500, False))[1]


def error_body(code: str, message: str, correlation_id: str) -> dict:
    return {"error": {"code": code, "message": message, "correlation_id": correlation_id}}
