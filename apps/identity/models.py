"""Identity models - User model and BrandAccount."""
from django.conf import settings
from django.contrib.auth.models import AbstractUser, UserManager as DjangoUserManager
from django.db import models

from apps.core.models import BaseModel


class CustomUserManager(DjangoUserManager):
    """Custom manager for User model to support username-free/email-driven creation in tests/APIs."""

    def get_queryset(self):
        return super().get_queryset().filter(deleted_at__isnull=True)

    def create_user(self, username=None, email=None, password=None, **extra_fields):
        if not email:
            raise ValueError("The email field must be set")

        if username is None:
            if email:
                username = email.split("@")[0]
            else:
                import uuid
                username = f"user_{uuid.uuid4().hex[:10]}"
        elif username == "":
            raise ValueError("The given username must be set")
        
        base_username = username
        counter = 1
        while self.filter(username=username).exists():
            username = f"{base_username}_{counter}"
            counter += 1
            
        return super().create_user(username, email, password, **extra_fields)

    def create_superuser(self, username=None, email=None, password=None, **extra_fields):
        if not email:
            raise ValueError("The email field must be set")

        if username is None:
            if email:
                username = email.split("@")[0]
            else:
                import uuid
                username = f"admin_{uuid.uuid4().hex[:10]}"
        elif username == "":
            raise ValueError("The given username must be set")
        
        base_username = username
        counter = 1
        while self.filter(username=username).exists():
            username = f"{base_username}_{counter}"
            counter += 1
            
        extra_fields.setdefault("role", "admin")
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser, BaseModel):
    """Custom User model for Pulse platform extending Django's AbstractUser.

    Inherits from AbstractUser: username, email, first_name, last_name,
    is_staff, is_active, is_superuser, password, last_login, date_joined.
    """

    objects = CustomUserManager()

    ROLE_CONSUMER = "consumer"
    ROLE_BRAND = "brand"
    ROLE_ADMIN = "admin"
    ROLE_OUTLET = "outlet"
    ROLE_CHOICES = [
        (ROLE_CONSUMER, "Consumer"),
        (ROLE_BRAND, "Brand"),
        (ROLE_ADMIN, "Admin"),
        (ROLE_OUTLET, "Outlet"),
    ]

    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_CONSUMER)
    phone = models.CharField(max_length=20, null=True, blank=True)
    requires_password_reset = models.BooleanField(default=False)

    class Meta:
        db_table = "identity_user"

    def __str__(self):
        return self.username or self.email or f"User({self.id})"


class BrandAccount(BaseModel):
    """Organization/tenant entity for multi-tenancy."""

    ONBOARDING_PENDING = "pending"
    ONBOARDING_APPROVED = "approved"
    ONBOARDING_REJECTED = "rejected"
    ONBOARDING_STATUS_CHOICES = [
        (ONBOARDING_PENDING, "Pending"),
        (ONBOARDING_APPROVED, "Approved"),
        (ONBOARDING_REJECTED, "Rejected"),
    ]

    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="owned_brands",
    )
    onboarding_status = models.CharField(
        max_length=20,
        choices=ONBOARDING_STATUS_CHOICES,
        default=ONBOARDING_PENDING,
    )
    num_outlets = models.PositiveIntegerField(default=0)
    outlets_configured = models.BooleanField(default=False)

    class Meta:
        db_table = "identity_brand_account"

    def __str__(self):
        return self.name


class TrustedDevice(BaseModel):
    """Trusted device for biometric/hardware-key authentication (WBS-08).

    Stores device public keys for cryptographic verification.
    Max 5 active trusted devices per user (enforced at view level).
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="trusted_devices",
    )
    device_id = models.CharField(
        max_length=255,
        help_text="Unique device identifier from client attestation.",
    )
    public_key = models.TextField(
        help_text="PEM-encoded public key from device attestation.",
    )
    key_fingerprint = models.CharField(
        max_length=64,
        help_text="SHA-256 fingerprint of the public key.",
    )
    device_name = models.CharField(
        max_length=255,
        help_text="Human-readable device label (e.g., 'iPhone 15 Pro').",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Deactivated on revocation or security events.",
    )
    last_used_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Last time this device was used for authentication.",
    )

    class Meta:
        db_table = "identity_trusted_device"
        ordering = ["-created_at"]

    def __str__(self):
        return f"TrustedDevice({self.device_name}:{self.device_id[:8]})"


class TOTPDevice(BaseModel):
    """TOTP device for multi-factor authentication (WBS-08).

    One-to-one with User. Stores base32-encoded secret and hashed backup codes.
    Used for brand/admin MFA enforcement.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="totp_device",
    )
    secret = models.CharField(
        max_length=64,
        help_text="Base32-encoded 160-bit TOTP secret (encrypted at rest).",
    )
    is_confirmed = models.BooleanField(
        default=False,
        help_text="True after first valid code verification.",
    )
    backup_codes = models.JSONField(
        default=list,
        help_text="List of hashed single-use backup codes.",
    )
    failed_attempts = models.IntegerField(
        default=0,
        help_text="Consecutive failed verification attempts.",
    )
    last_failed_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp of last failed verification attempt.",
    )

    class Meta:
        db_table = "identity_totp_device"

    def __str__(self):
        return f"TOTPDevice(user={self.user_id}, confirmed={self.is_confirmed})"


class Outlet(BaseModel):
    """Individual outlet/location belonging to a BrandAccount.

    Each outlet has a dedicated User (role=outlet) for independent login
    and an FK back to the parent BrandAccount.
    """

    brand_account = models.ForeignKey(
        BrandAccount,
        on_delete=models.CASCADE,
        related_name="outlets",
    )
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="outlet_profile",
    )
    name = models.CharField(max_length=255)
    phone = models.CharField(max_length=20)
    address = models.TextField()
    operating_hours = models.JSONField(null=True, blank=True)
    tax_id = models.CharField(max_length=100, null=True, blank=True)
    registration_id = models.CharField(max_length=100, null=True, blank=True)

    class Meta:
        db_table = "identity_outlet"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} ({self.brand_account.name})"
