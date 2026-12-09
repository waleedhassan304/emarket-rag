"""Seed default MobileAppConfig for iOS and Android."""
import os

from django.db import migrations


def seed_mobile_config(apps, schema_editor):
    """Create default iOS and Android MobileAppConfig records."""
    MobileAppConfig = apps.get_model("mobile", "MobileAppConfig")

    env = os.environ.get("DJANGO_ENV", "development")
    if env == "production":
        return  # skip demo config in production

    configs = [
        {"platform": "ios", "min_supported_version": "1.0.0", "latest_version": "1.0.0", "maintenance_mode": False},
        {"platform": "android", "min_supported_version": "1.0.0", "latest_version": "1.0.0", "maintenance_mode": False},
    ]
    for cfg in configs:
        MobileAppConfig.objects.get_or_create(platform=cfg["platform"], defaults=cfg)


def reverse_mobile_config(apps, schema_editor):
    """Remove seeded MobileAppConfig records."""
    MobileAppConfig = apps.get_model("mobile", "MobileAppConfig")
    MobileAppConfig.objects.filter(platform__in=["ios", "android"]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("mobile", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_mobile_config, reverse_mobile_config),
    ]
