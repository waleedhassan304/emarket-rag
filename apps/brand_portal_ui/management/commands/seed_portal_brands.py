"""Make the two sandbox brand owners (BrewHaus, Daily Grind) login-ready for the portal.

SANDBOX ONLY. This command sets a known password, clears the password-reset flag,
approves onboarding, ensures at least one outlet exists, and enrolls a FIXED
(deterministic) TOTP secret so a tester can log into /portal/ immediately. It prints
the credentials, brand UUID, otpauth:// provisioning URI, and the current TOTP code.

Never run this against a production database.
"""
import base64
import hashlib

import pyotp
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.identity.models import BrandAccount, Outlet, TOTPDevice, User
from apps.identity.services.mfa import TOTPService

# Sandbox-only known password for the two seeded brand owners.
SANDBOX_PASSWORD = "SandboxPortal!123"


def _fixed_totp_secret(seed: str) -> str:
    """Derive a deterministic, valid base32 TOTP secret from a fixed seed.

    Uses a SHA-256 digest so the secret is stable across runs and always valid
    base32 (no hand-crafted alphabet mistakes).
    """
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return base64.b32encode(digest).decode("ascii").rstrip("=")


# Deterministic (fixed) TOTP secrets so the printed URI/code stay stable across
# re-runs. Sandbox only — safe to expose for these test brands.
BRANDS = [
    {
        "brand_id": "f5be3ebd-9dac-49f4-a6ab-5d4c6342e384",
        "label": "BrewHaus",
        "totp_secret": _fixed_totp_secret("pulse-portal-sandbox-brewhaus"),
    },
    {
        "brand_id": "c4f6dc58-6f32-47b1-a1e4-4e71d01852d6",
        "label": "Daily Grind",
        "totp_secret": _fixed_totp_secret("pulse-portal-sandbox-daily-grind"),
    },
]


class Command(BaseCommand):
    help = "Make the seeded sandbox brands (BrewHaus, Daily Grind) login-ready for /portal/ (SANDBOX ONLY)."

    def handle(self, *args, **options):
        self.stdout.write(self.style.WARNING(
            "=" * 70 + "\n"
            "SANDBOX ONLY: prints plaintext passwords and TOTP secrets for the\n"
            "two seeded test brands. Do NOT run against production.\n"
            + "=" * 70
        ))

        totp_service = TOTPService()
        any_seeded = False

        for entry in BRANDS:
            brand = BrandAccount.objects.filter(id=entry["brand_id"]).first()
            if brand is None:
                self.stdout.write(self.style.ERROR(
                    f"{entry['label']} ({entry['brand_id']}) not found. "
                    "Run the base sandbox seed first, then re-run this command."
                ))
                continue

            owner = brand.owner
            if owner is None:
                self.stdout.write(self.style.ERROR(
                    f"{brand.name} has no owner user. "
                    "Run the base sandbox seed first, then re-run this command."
                ))
                continue

            secret = entry["totp_secret"]
            with transaction.atomic():
                self._make_owner_login_ready(owner, secret)
                self._approve_and_ensure_outlet(brand)

            any_seeded = True
            self._print_credentials(brand, owner, secret, totp_service)

        if not any_seeded:
            self.stdout.write(self.style.ERROR(
                "\nNo brands were seeded. Ensure the base sandbox seed has created "
                "BrewHaus and Daily Grind (with owners) before running this command."
            ))
            return

        self.stdout.write(self.style.SUCCESS("\nPortal brands are login-ready."))

    def _make_owner_login_ready(self, owner, secret):
        """Set a known password, clear the reset flag, and enroll the fixed TOTP secret."""
        owner.set_password(SANDBOX_PASSWORD)
        owner.requires_password_reset = False
        owner.save(update_fields=["password", "requires_password_reset", "updated_at"])

        # Enroll (or re-enroll) the deterministic TOTP secret; confirmed so MFA passes.
        TOTPDevice.objects.update_or_create(
            user=owner,
            defaults={
                "secret": secret,
                "is_confirmed": True,
                "backup_codes": [],
                "failed_attempts": 0,
                "last_failed_at": None,
            },
        )

    def _approve_and_ensure_outlet(self, brand):
        """Approve onboarding and ensure >=1 outlet so the onboarding gate passes."""
        update_fields = []
        if brand.onboarding_status != BrandAccount.ONBOARDING_APPROVED:
            brand.onboarding_status = BrandAccount.ONBOARDING_APPROVED
            update_fields.append("onboarding_status")

        # Ensure at least one outlet exists (idempotent — reuse if present).
        if not Outlet.objects.filter(brand_account=brand).exists():
            self._create_sandbox_outlet(brand)

        if not brand.outlets_configured:
            brand.outlets_configured = True
            update_fields.append("outlets_configured")

        if brand.num_outlets < 1:
            brand.num_outlets = Outlet.objects.filter(brand_account=brand).count() or 1
            update_fields.append("num_outlets")

        if update_fields:
            update_fields.append("updated_at")
            brand.save(update_fields=update_fields)

    def _create_sandbox_outlet(self, brand):
        """Create a single sandbox outlet (with its own outlet user) for the brand."""
        outlet_email = f"outlet+{brand.slug}@sandbox.local"
        outlet_user = User.objects.filter(email=outlet_email).first()
        if outlet_user is None:
            outlet_user = User(
                username=f"outlet_{brand.slug}",
                email=outlet_email,
                role=User.ROLE_OUTLET,
                phone="+10000000000",
            )
            outlet_user.set_unusable_password()
            outlet_user.save()

        Outlet.objects.create(
            brand_account=brand,
            user=outlet_user,
            name=f"{brand.name} Main Outlet",
            phone="+10000000000",
            address="123 Sandbox Street",
        )

    def _print_credentials(self, brand, owner, secret, totp_service):
        """Print the login-ready credentials for the tester (sandbox only)."""
        email = owner.email or owner.username
        provisioning_uri = totp_service.generate_provisioning_uri(secret, email)
        current_code = pyotp.TOTP(secret).now()

        self.stdout.write(self.style.SUCCESS("\n" + "-" * 70))
        self.stdout.write(self.style.SUCCESS(f"Brand:            {brand.name}"))
        self.stdout.write(self.style.SUCCESS(f"Brand UUID:       {brand.id}"))
        self.stdout.write(self.style.SUCCESS(f"Login email:      {email}"))
        self.stdout.write(self.style.SUCCESS(f"Password:         {SANDBOX_PASSWORD}"))
        self.stdout.write(self.style.SUCCESS(f"TOTP secret:      {secret}"))
        self.stdout.write(self.style.SUCCESS(f"otpauth URI:      {provisioning_uri}"))
        self.stdout.write(self.style.SUCCESS(f"Current TOTP:     {current_code}"))
        self.stdout.write(self.style.SUCCESS("-" * 70))
