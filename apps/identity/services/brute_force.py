"""Brute force protection service with exponential backoff lockouts.

Uses Redis (via django.core.cache) to track failed login attempts per username
and IP address. Lockouts escalate on repeated violations: 60s → 120s → 240s →
480s → 960s (capped). Keys auto-expire via TTL.
"""
import json
import logging
import time

from django.core.cache import cache

logger = logging.getLogger("pulse.security")


class BruteForceGuard:
    """Redis-based brute force protection with exponential backoff.

    Key patterns:
        bf:username:{username} — tracks failures per user
        bf:ip:{ip}            — tracks failures per IP

    Stored value (JSON):
        {"attempts": int, "lockout_level": int, "locked_until": float|null}
    """

    LOCKOUT_DURATIONS = [60, 120, 240, 480, 960]  # seconds (escalating)
    MAX_ATTEMPTS = 5
    KEY_PREFIX_USERNAME = "bf:username:"
    KEY_PREFIX_IP = "bf:ip:"

    def _get_key(self, prefix: str, identifier: str) -> str:
        """Build a Redis cache key."""
        return f"{prefix}{identifier}"

    def _get_state(self, key: str) -> dict:
        """Retrieve brute force state from cache."""
        raw = cache.get(key)
        if raw is None:
            return {"attempts": 0, "lockout_level": 0, "locked_until": None}
        if isinstance(raw, str):
            return json.loads(raw)
        return raw

    def _set_state(self, key: str, state: dict, ttl: int) -> None:
        """Persist brute force state with TTL."""
        cache.set(key, json.dumps(state), ttl)

    def _check_identifier_lockout(self, key: str) -> tuple[bool, int]:
        """Check lockout state for a single identifier.

        Returns:
            (is_locked, retry_after_seconds)
        """
        state = self._get_state(key)
        locked_until = state.get("locked_until")

        if locked_until is not None:
            now = time.time()
            if now < locked_until:
                retry_after = int(locked_until - now) + 1
                return True, retry_after

        return False, 0

    def check_lockout(self, username: str, ip: str) -> tuple[bool, int]:
        """Check if username or IP is currently locked out.

        Args:
            username: The login username/email being attempted.
            ip: The client IP address.

        Returns:
            Tuple of (is_locked, retry_after_seconds). If locked,
            retry_after_seconds indicates when the lock expires.
        """
        # Check username lockout
        username_key = self._get_key(self.KEY_PREFIX_USERNAME, username)
        locked, retry_after = self._check_identifier_lockout(username_key)
        if locked:
            return True, retry_after

        # Check IP lockout
        ip_key = self._get_key(self.KEY_PREFIX_IP, ip)
        locked, retry_after = self._check_identifier_lockout(ip_key)
        if locked:
            return True, retry_after

        return False, 0

    def _record_failure_for_key(self, key: str) -> int | None:
        """Record a failure for a single identifier key, triggering lockout if needed.

        Returns:
            Lockout duration in seconds if lockout was triggered, None otherwise.
        """
        state = self._get_state(key)
        state["attempts"] = state.get("attempts", 0) + 1

        if state["attempts"] >= self.MAX_ATTEMPTS:
            # Trigger lockout at current escalation level
            level = state.get("lockout_level", 0)
            duration = self.LOCKOUT_DURATIONS[
                min(level, len(self.LOCKOUT_DURATIONS) - 1)
            ]
            state["locked_until"] = time.time() + duration
            state["lockout_level"] = level + 1
            state["attempts"] = 0  # Reset counter for next cycle

            # TTL matches lockout duration + buffer for next window
            ttl = duration + 900  # lockout + 15min window
            self._set_state(key, state, ttl)
            return duration
        else:
            # Store with 15-minute window TTL
            self._set_state(key, state, 900)
            return None

    def record_failure(self, username: str, ip: str) -> None:
        """Record a failed login attempt for both username and IP.

        Increments failure counters and triggers lockout when threshold (5)
        is reached. Logs security event on lockout.

        Args:
            username: The login username/email that failed.
            ip: The client IP address.
        """
        username_key = self._get_key(self.KEY_PREFIX_USERNAME, username)
        ip_key = self._get_key(self.KEY_PREFIX_IP, ip)

        username_duration = self._record_failure_for_key(username_key)
        ip_duration = self._record_failure_for_key(ip_key)

        # Log security events on lockout
        if username_duration is not None:
            logger.warning(
                "Brute force lockout triggered: username=%s, ip=%s, "
                "lockout_duration=%ds",
                username,
                ip,
                username_duration,
            )

        if ip_duration is not None:
            logger.warning(
                "Brute force IP lockout triggered: ip=%s, username=%s, "
                "lockout_duration=%ds",
                ip,
                username,
                ip_duration,
            )

    def reset(self, username: str) -> None:
        """Reset failure state on successful login.

        Clears the username key. The IP key is NOT reset here since other
        users may share the same IP address.

        Args:
            username: The username that successfully authenticated.
        """
        username_key = self._get_key(self.KEY_PREFIX_USERNAME, username)
        cache.delete(username_key)
