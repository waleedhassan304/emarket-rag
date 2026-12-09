"""MFA/TOTP service for multi-factor authentication.

Provides TOTP secret generation, code verification with time-step tolerance,
backup code management, and rate limiting for failed verification attempts.
Uses pyotp for TOTP operations and hashlib for backup code hashing.
"""
import hashlib
import logging
import secrets
import string

import pyotp
from django.utils import timezone

logger = logging.getLogger("pulse.auth")

# TOTP configuration
TOTP_ISSUER = "Pulse"
TOTP_DIGITS = 6
TOTP_INTERVAL = 30  # seconds per time step
TOTP_VALID_WINDOW = 1  # ±1 time step tolerance

# Backup code configuration
BACKUP_CODE_COUNT = 10
BACKUP_CODE_LENGTH = 8
BACKUP_CODE_CHARS = string.ascii_letters + string.digits  # alphanumeric

# Rate limiting configuration
MFA_MAX_FAILED_ATTEMPTS = 5
MFA_LOCKOUT_WINDOW_MINUTES = 15
MFA_COOLDOWN_MINUTES = 5


class TOTPService:
    """TOTP-based multi-factor authentication service.

    Provides:
        - Secret generation (160-bit, base32-encoded)
        - otpauth:// URI generation for authenticator apps
        - Code verification with ±1 time step tolerance
        - Backup code generation and verification (single-use)
        - Failed attempt tracking with lockout enforcement
    """

    def generate_secret(self) -> str:
        """Generate a 160-bit TOTP secret (base32-encoded).

        Returns:
            Base32-encoded secret string (32 characters).
        """
        return pyotp.random_base32(length=32)

    def generate_provisioning_uri(self, secret: str, username: str) -> str:
        """Build an otpauth:// URI for authenticator app enrollment.

        Args:
            secret: Base32-encoded TOTP secret.
            username: The user's identifier (email or username).

        Returns:
            otpauth:// URI string suitable for QR code generation.
        """
        totp = pyotp.TOTP(secret, digits=TOTP_DIGITS, interval=TOTP_INTERVAL)
        return totp.provisioning_uri(name=username, issuer_name=TOTP_ISSUER)

    def verify_code(self, secret: str, code: str) -> bool:
        """Verify a TOTP code with ±1 time step tolerance.

        Args:
            secret: Base32-encoded TOTP secret.
            code: The 6-digit TOTP code to verify.

        Returns:
            True if the code is valid for the current or adjacent time steps.
        """
        totp = pyotp.TOTP(secret, digits=TOTP_DIGITS, interval=TOTP_INTERVAL)
        return totp.verify(code, valid_window=TOTP_VALID_WINDOW)

    def generate_backup_codes(self) -> list[str]:
        """Generate 10 single-use backup codes (8 alphanumeric chars each).

        Returns:
            List of 10 plaintext backup code strings.
        """
        codes = []
        for _ in range(BACKUP_CODE_COUNT):
            code = "".join(
                secrets.choice(BACKUP_CODE_CHARS)
                for _ in range(BACKUP_CODE_LENGTH)
            )
            codes.append(code)
        return codes

    def hash_backup_code(self, code: str) -> str:
        """Hash a backup code using SHA-256.

        Args:
            code: Plaintext backup code string.

        Returns:
            Hex-encoded SHA-256 hash of the code.
        """
        return hashlib.sha256(code.encode("utf-8")).hexdigest()

    def hash_backup_codes(self, codes: list[str]) -> list[str]:
        """Hash a list of backup codes for storage.

        Args:
            codes: List of plaintext backup code strings.

        Returns:
            List of hex-encoded SHA-256 hashes.
        """
        return [self.hash_backup_code(code) for code in codes]

    def verify_backup_code(self, code: str, hashed_codes: list[str]) -> tuple[bool, list[str]]:
        """Check a backup code against stored hashes and remove if valid.

        Backup codes are single-use. On successful verification the used
        code is removed from the list.

        Args:
            code: Plaintext backup code to verify.
            hashed_codes: List of stored hashed backup codes.

        Returns:
            Tuple of (is_valid, updated_hashed_codes). If valid, the used
            code's hash is removed from the returned list.
        """
        code_hash = self.hash_backup_code(code)
        if code_hash in hashed_codes:
            updated = [h for h in hashed_codes if h != code_hash]
            return True, updated
        return False, hashed_codes

    def check_rate_limit(self, totp_device) -> tuple[bool, int]:
        """Check if the user is rate-limited from MFA attempts.

        Enforces a 5-attempt lockout within a 15-minute window with a
        5-minute cooldown period after lockout.

        Args:
            totp_device: The TOTPDevice model instance.

        Returns:
            Tuple of (is_locked, retry_after_seconds). If locked,
            retry_after_seconds indicates when attempts can resume.
        """
        if totp_device.failed_attempts < MFA_MAX_FAILED_ATTEMPTS:
            return False, 0

        if totp_device.last_failed_at is None:
            return False, 0

        now = timezone.now()
        window_start = now - timezone.timedelta(minutes=MFA_LOCKOUT_WINDOW_MINUTES)

        # If last failure is outside the window, reset
        if totp_device.last_failed_at < window_start:
            return False, 0

        # Within window and at max attempts — enforce cooldown
        cooldown_expires = totp_device.last_failed_at + timezone.timedelta(
            minutes=MFA_COOLDOWN_MINUTES
        )
        if now < cooldown_expires:
            retry_after = int((cooldown_expires - now).total_seconds()) + 1
            return True, retry_after

        return False, 0

    def record_failed_attempt(self, totp_device) -> None:
        """Record a failed TOTP verification attempt.

        Increments the failure counter and updates the last_failed_at timestamp.
        Saves the model instance.

        Args:
            totp_device: The TOTPDevice model instance to update.
        """
        now = timezone.now()
        window_start = now - timezone.timedelta(minutes=MFA_LOCKOUT_WINDOW_MINUTES)

        # Reset counter if outside the tracking window
        if totp_device.last_failed_at and totp_device.last_failed_at < window_start:
            totp_device.failed_attempts = 0

        totp_device.failed_attempts += 1
        totp_device.last_failed_at = now
        totp_device.save(update_fields=["failed_attempts", "last_failed_at"])

        if totp_device.failed_attempts >= MFA_MAX_FAILED_ATTEMPTS:
            logger.warning(
                "MFA rate limit reached: user_id=%s, attempts=%d",
                totp_device.user_id,
                totp_device.failed_attempts,
            )

    def reset_failed_attempts(self, totp_device) -> None:
        """Reset the failed attempt counter after successful verification.

        Args:
            totp_device: The TOTPDevice model instance to reset.
        """
        if totp_device.failed_attempts > 0:
            totp_device.failed_attempts = 0
            totp_device.last_failed_at = None
            totp_device.save(update_fields=["failed_attempts", "last_failed_at"])
