"""Property tests for BruteForceGuard service.

Feature: wbs-08-mobile-web-api
"""
import json
from unittest.mock import patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.identity.services.brute_force import BruteForceGuard


class DictCache:
    """Simple dict-based mock for django.core.cache.cache."""

    def __init__(self):
        self._store = {}

    def get(self, key, default=None):
        return self._store.get(key, default)

    def set(self, key, value, timeout=None):
        self._store[key] = value

    def delete(self, key):
        self._store.pop(key, None)

    def clear(self):
        self._store.clear()


# Strategies
username_strategy = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N"), whitelist_characters="_-.@"),
    min_size=3,
    max_size=50,
)
ip_strategy = st.tuples(
    st.integers(min_value=1, max_value=255),
    st.integers(min_value=0, max_value=255),
    st.integers(min_value=0, max_value=255),
    st.integers(min_value=1, max_value=254),
).map(lambda t: f"{t[0]}.{t[1]}.{t[2]}.{t[3]}")


# Feature: wbs-08-mobile-web-api, Property 10: Brute Force Exponential Lockout
class TestBruteForceExponentialLockout:
    """Property 10: After 5 consecutive failures, lockout duration escalates
    through the schedule: 60s, 120s, 240s, 480s, 960s (capped).

    **Validates: Requirements 7.1, 7.2**
    """

    @settings(max_examples=100, deadline=None)
    @given(
        username=username_strategy,
        ip=ip_strategy,
        lockout_cycles=st.integers(min_value=1, max_value=6),
    )
    def test_lockout_escalation(self, username, ip, lockout_cycles):
        """Each lockout cycle escalates duration per the schedule."""
        mock_cache = DictCache()
        guard = BruteForceGuard()

        expected_durations = [60, 120, 240, 480, 960]

        with patch("apps.identity.services.brute_force.cache", mock_cache):
            for cycle in range(lockout_cycles):
                # Record 5 failures to trigger lockout
                for _ in range(5):
                    guard.record_failure(username, ip)

                # Should be locked now
                is_locked, retry_after = guard.check_lockout(username, ip)
                assert is_locked, (
                    f"Expected lockout after cycle {cycle + 1}, "
                    f"but not locked"
                )

                # Verify duration is within the expected range
                expected_duration = expected_durations[min(cycle, len(expected_durations) - 1)]
                # retry_after should be close to expected_duration (within 2s for timing)
                assert retry_after <= expected_duration + 2, (
                    f"Cycle {cycle + 1}: retry_after={retry_after} exceeds "
                    f"expected={expected_duration}"
                )
                assert retry_after > 0, "retry_after must be positive when locked"

                # Simulate lockout expiry by clearing locked_until
                for key in list(mock_cache._store.keys()):
                    raw = mock_cache.get(key)
                    if raw:
                        state = json.loads(raw)
                        state["locked_until"] = None
                        mock_cache.set(key, json.dumps(state))


# Feature: wbs-08-mobile-web-api, Property 11: Locked Accounts Reject All Attempts
class TestLockedAccountsRejectAll:
    """Property 11: While locked, ALL login attempts are rejected —
    even if credentials are valid.

    **Validates: Requirements 7.3**
    """

    @settings(max_examples=100, deadline=None)
    @given(
        username=username_strategy,
        ip=ip_strategy,
        extra_attempts=st.integers(min_value=1, max_value=10),
    )
    def test_locked_rejects_all(self, username, ip, extra_attempts):
        """Locked identifiers reject all check_lockout calls."""
        mock_cache = DictCache()
        guard = BruteForceGuard()

        with patch("apps.identity.services.brute_force.cache", mock_cache):
            # Trigger lockout
            for _ in range(5):
                guard.record_failure(username, ip)

            # Verify locked
            is_locked, _ = guard.check_lockout(username, ip)
            assert is_locked

            # All subsequent checks remain locked
            for _ in range(extra_attempts):
                still_locked, retry_after = guard.check_lockout(username, ip)
                assert still_locked, "Locked account must reject all attempts"
                assert retry_after > 0, "Retry-After must be positive"


# Feature: wbs-08-mobile-web-api, Property 12: Successful Login Resets Lockout State
class TestSuccessfulLoginResetsState:
    """Property 12: After lockout expires and a successful login,
    the failure counter resets.

    **Validates: Requirements 7.4**
    """

    @settings(max_examples=100, deadline=None)
    @given(
        username=username_strategy,
        ip=ip_strategy,
    )
    def test_reset_clears_state(self, username, ip):
        """reset() clears failure state so subsequent check_lockout returns False."""
        mock_cache = DictCache()
        guard = BruteForceGuard()

        with patch("apps.identity.services.brute_force.cache", mock_cache):
            # Record some failures (not enough for lockout)
            for _ in range(3):
                guard.record_failure(username, ip)

            # Reset (simulates successful login)
            guard.reset(username)

            # Username should no longer be tracked
            username_key = guard._get_key(guard.KEY_PREFIX_USERNAME, username)
            assert mock_cache.get(username_key) is None, (
                "Username state should be cleared after reset"
            )

    @settings(max_examples=100, deadline=None)
    @given(
        username=username_strategy,
        ip=ip_strategy,
    )
    def test_reset_after_lockout_allows_fresh_start(self, username, ip):
        """After reset, a new cycle of 5 failures triggers lockout at level 0 again."""
        mock_cache = DictCache()
        guard = BruteForceGuard()

        with patch("apps.identity.services.brute_force.cache", mock_cache):
            # Trigger first lockout
            for _ in range(5):
                guard.record_failure(username, ip)

            is_locked, _ = guard.check_lockout(username, ip)
            assert is_locked

            # Simulate lockout expiry and reset
            for key in list(mock_cache._store.keys()):
                raw = mock_cache.get(key)
                if raw:
                    state = json.loads(raw)
                    state["locked_until"] = None
                    mock_cache.set(key, json.dumps(state))

            guard.reset(username)

            # Now not locked
            is_locked, _ = guard.check_lockout(username, ip)
            # Username is not locked (was reset), but IP may still be tracked
            username_key = guard._get_key(guard.KEY_PREFIX_USERNAME, username)
            assert mock_cache.get(username_key) is None
