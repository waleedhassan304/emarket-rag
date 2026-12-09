"""Property tests for TOTP/MFA service.

Feature: wbs-08-mobile-web-api
"""
import time

import pytest
import pyotp
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.identity.services.mfa import (
    BACKUP_CODE_CHARS,
    BACKUP_CODE_COUNT,
    BACKUP_CODE_LENGTH,
    TOTP_INTERVAL,
    TOTP_VALID_WINDOW,
    TOTPService,
)


# Strategies
secret_strategy = st.builds(lambda: pyotp.random_base32(length=32))


# Feature: wbs-08-mobile-web-api, Property 8: TOTP Validation Window
class TestTOTPValidationWindow:
    """Property 8: Codes generated for the current time step, the immediately
    preceding step, and the immediately following step SHALL all be accepted.
    All other codes SHALL be rejected.

    **Validates: Requirements 6.3, 6.4**
    """

    @settings(max_examples=100, deadline=None)
    @given(data=st.data())
    def test_current_and_adjacent_steps_accepted(self, data):
        """Codes for current ±1 time step are accepted."""
        service = TOTPService()
        secret = service.generate_secret()

        totp = pyotp.TOTP(secret, digits=6, interval=TOTP_INTERVAL)
        now = time.time()

        # Current step
        current_code = totp.at(now)
        assert service.verify_code(secret, current_code), (
            "Current time step code must be accepted"
        )

        # Previous step
        prev_code = totp.at(now - TOTP_INTERVAL)
        assert service.verify_code(secret, prev_code), (
            "Previous time step code must be accepted (±1 window)"
        )

        # Next step
        next_code = totp.at(now + TOTP_INTERVAL)
        assert service.verify_code(secret, next_code), (
            "Next time step code must be accepted (±1 window)"
        )

    @settings(max_examples=100, deadline=None)
    @given(
        offset_steps=st.integers(min_value=2, max_value=10),
    )
    def test_codes_outside_window_rejected(self, offset_steps):
        """Codes more than ±1 steps away are rejected."""
        service = TOTPService()
        secret = service.generate_secret()

        totp = pyotp.TOTP(secret, digits=6, interval=TOTP_INTERVAL)
        now = time.time()

        # Code from far in the past
        past_code = totp.at(now - (TOTP_INTERVAL * offset_steps))
        # Code from far in the future
        future_code = totp.at(now + (TOTP_INTERVAL * offset_steps))

        assert not service.verify_code(secret, past_code), (
            f"Code from {offset_steps} steps in the past must be rejected"
        )
        assert not service.verify_code(secret, future_code), (
            f"Code from {offset_steps} steps in the future must be rejected"
        )


# Feature: wbs-08-mobile-web-api, Property 9: Backup Codes Format and Single-Use
class TestBackupCodesFormatAndSingleUse:
    """Property 9: Enrollment generates exactly 10 backup codes, each 8
    alphanumeric characters. Used codes are permanently invalidated.

    **Validates: Requirements 6.5**
    """

    @settings(max_examples=100, deadline=None)
    @given(data=st.data())
    def test_backup_codes_format(self, data):
        """Exactly 10 codes, each 8 alphanumeric characters."""
        service = TOTPService()
        codes = service.generate_backup_codes()

        assert len(codes) == BACKUP_CODE_COUNT, (
            f"Expected {BACKUP_CODE_COUNT} codes, got {len(codes)}"
        )

        for code in codes:
            assert len(code) == BACKUP_CODE_LENGTH, (
                f"Expected {BACKUP_CODE_LENGTH} chars, got {len(code)}: '{code}'"
            )
            assert all(c in BACKUP_CODE_CHARS for c in code), (
                f"Code '{code}' contains non-alphanumeric characters"
            )

    @settings(max_examples=100, deadline=None)
    @given(code_index=st.integers(min_value=0, max_value=9))
    def test_backup_code_single_use(self, code_index):
        """A backup code works once and is rejected on reuse."""
        service = TOTPService()
        codes = service.generate_backup_codes()
        hashed_codes = service.hash_backup_codes(codes)

        target_code = codes[code_index]

        # First use: should succeed
        is_valid, updated_hashes = service.verify_backup_code(target_code, hashed_codes)
        assert is_valid, f"Backup code at index {code_index} must be valid on first use"

        # Second use: should fail (code removed from list)
        is_valid_again, _ = service.verify_backup_code(target_code, updated_hashes)
        assert not is_valid_again, (
            f"Backup code at index {code_index} must be rejected on reuse"
        )

    @settings(max_examples=100, deadline=None)
    @given(data=st.data())
    def test_all_codes_unique(self, data):
        """All generated backup codes are unique."""
        service = TOTPService()
        codes = service.generate_backup_codes()

        assert len(set(codes)) == len(codes), "Backup codes must be unique"

    @settings(max_examples=100, deadline=None)
    @given(
        wrong_code=st.text(
            alphabet=st.characters(whitelist_categories=("L", "N")),
            min_size=8,
            max_size=8,
        )
    )
    def test_invalid_code_rejected(self, wrong_code):
        """Random codes not in the set are rejected."""
        service = TOTPService()
        codes = service.generate_backup_codes()
        hashed_codes = service.hash_backup_codes(codes)

        # Skip if by chance the random code matches one of the generated codes
        if wrong_code in codes:
            return

        is_valid, unchanged = service.verify_backup_code(wrong_code, hashed_codes)
        assert not is_valid, "Random code not in set must be rejected"
        assert unchanged == hashed_codes, "Hash list must not change on invalid code"
