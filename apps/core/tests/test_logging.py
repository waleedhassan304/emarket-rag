"""Unit tests for apps.core.logging module."""
import logging

import pytest

from apps.core.logging import (
    CorrelationIdFilter,
    PIIFilter,
    get_correlation_id,
    set_correlation_id,
)


class TestCorrelationId:
    """Test correlation ID contextvar helpers."""

    def test_default_value(self):
        assert get_correlation_id() == "-" or isinstance(get_correlation_id(), str)

    def test_set_and_get(self):
        set_correlation_id("abc-123")
        assert get_correlation_id() == "abc-123"
        # Reset
        set_correlation_id("-")


class TestCorrelationIdFilter:
    """Test CorrelationIdFilter injects correlation_id into records."""

    def test_injects_correlation_id(self):
        set_correlation_id("test-cid-456")
        filt = CorrelationIdFilter()
        record = logging.LogRecord("test", logging.INFO, "", 0, "msg", (), None)
        result = filt.filter(record)
        assert result is True
        assert record.correlation_id == "test-cid-456"
        set_correlation_id("-")


class TestPIIFilter:
    """Test PIIFilter scrubs sensitive data from log messages."""

    def setup_method(self):
        self.filt = PIIFilter()

    def _make_record(self, msg, args=None):
        record = logging.LogRecord("test", logging.INFO, "", 0, msg, args, None)
        return record

    def test_scrubs_email(self):
        record = self._make_record("User email is user@example.com ok")
        self.filt.filter(record)
        assert "user@example.com" not in record.msg
        assert "***REDACTED***" in record.msg

    def test_scrubs_phone(self):
        record = self._make_record("Phone: +1-555-123-4567 here")
        self.filt.filter(record)
        assert "+1-555-123-4567" not in record.msg
        assert "***REDACTED***" in record.msg

    def test_scrubs_password(self):
        record = self._make_record("password=secret123 done")
        self.filt.filter(record)
        assert "secret123" not in record.msg
        assert "***REDACTED***" in record.msg

    def test_leaves_non_pii_unchanged(self):
        record = self._make_record("Normal log message with no PII")
        self.filt.filter(record)
        assert record.msg == "Normal log message with no PII"

    def test_scrubs_args(self):
        record = self._make_record("User %s logged in", ("admin@corp.io",))
        self.filt.filter(record)
        assert "admin@corp.io" not in str(record.args)
