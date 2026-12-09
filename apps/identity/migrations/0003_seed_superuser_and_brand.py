"""Seed platform superuser and default BrandAccount."""
import os

from django.db import migrations


def seed_identity(apps, schema_editor):
    """Create platform superuser, role-based test users, and default BrandAccount."""
    from django.contrib.auth.hashers import make_password

    User = apps.get_model("identity", "User")
    BrandAccount = apps.get_model("identity", "BrandAccount")

    env = os.environ.get("DJANGO_ENV", "development")
    password = os.environ.get("SEED_SUPERUSER_PASSWORD", "PulseAdmin123!")
    brand_name = os.environ.get("SEED_BRAND_NAME", "Pulse Default")

    # Superuser (always created — essential system record)
    user, created = User.objects.get_or_create(
        username="admin",
        defaults={
            "email": "admin@pulse.local",
            "is_superuser": True,
            "is_staff": True,
            "role": "admin",
            "password": make_password(password),
        },
    )

    # Role-based test users (skip in production)
    if env != "production":
        test_users = [
            {"username": "brand_owner", "email": "brand_owner@pulse.local", "role": "brand", "is_staff": True},
            {"username": "brand_admin", "email": "brand_admin@pulse.local", "role": "brand", "is_staff": True},
            {"username": "brand_staff", "email": "brand_staff@pulse.local", "role": "brand", "is_staff": False},
            {"username": "consumer", "email": "consumer@pulse.local", "role": "consumer", "is_staff": False},
        ]
        seed_password = make_password(os.environ.get("SEED_USER_PASSWORD", "PulseTest123!"))
        for user_data in test_users:
            User.objects.get_or_create(
                username=user_data["username"],
                defaults={
                    "email": user_data["email"],
                    "is_superuser": False,
                    "is_staff": user_data["is_staff"],
                    "role": user_data["role"],
                    "password": seed_password,
                },
            )

    # Default BrandAccount (skip in production)
    if env != "production":
        BrandAccount.objects.get_or_create(
            slug="pulse-default",
            defaults={
                "name": brand_name,
                "is_active": True,
                "owner": user,
            },
        )


def reverse_identity(apps, schema_editor):
    """Remove seeded superuser, test users, and BrandAccount."""
    User = apps.get_model("identity", "User")
    BrandAccount = apps.get_model("identity", "BrandAccount")

    BrandAccount.objects.filter(slug="pulse-default").delete()
    User.objects.filter(
        username__in=["admin", "brand_owner", "brand_admin", "brand_staff", "consumer"],
        email__endswith="@pulse.local",
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("identity", "0002_trusteddevice_totpdevice"),
    ]

    operations = [
        migrations.RunPython(seed_identity, reverse_identity),
    ]
