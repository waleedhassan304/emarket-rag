"""Structured logging utilities: correlation ID filter and PII filter."""
import contextvars
import logging
import re

# Thread-safe correlation ID storage
_correlation_id: contextvars.ContextVar[str] = contextvars.ContextVar(
    "correlation_id", default="-"
)


def set_correlation_id(cid: str) -> None:
    """Set the correlation ID for the current context."""
    _correlation_id.set(cid)


def get_correlation_id() -> str:
    """Get the correlation ID for the current context."""
    return _correlation_id.get()


class CorrelationIdFilter(logging.Filter):
    """Inject correlation_id into every log record."""

    def filter(self, record):
        record.correlation_id = get_correlation_id()
        return True


class PIIFilter(logging.Filter):
    """Strip PII patterns from log record messages."""

    EMAIL_RE = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
    PHONE_RE = re.compile(r"\+?\d[\d\-\s]{7,}\d")
    PASSWORD_RE = re.compile(
        r"(password|passwd|pwd|secret|token)[\"']?\s*[:=]\s*[\"']?[^\s,;\"']+",
        re.IGNORECASE,
    )

    REDACTED = "***REDACTED***"

    def filter(self, record):
        if record.msg and isinstance(record.msg, str):
            record.msg = self._scrub(record.msg)
        if record.args:
            record.args = tuple(
                self._scrub(str(a)) if isinstance(a, str) else a for a in record.args
            )
        return True

    def _scrub(self, text: str) -> str:
        text = self.EMAIL_RE.sub(self.REDACTED, text)
        text = self.PHONE_RE.sub(self.REDACTED, text)
        text = self.PASSWORD_RE.sub(self.REDACTED, text)
        return text
