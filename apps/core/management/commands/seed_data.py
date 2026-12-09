"""Seed database with baseline data for development."""
from django.apps import apps as django_apps
from django.core.management.base import BaseCommand
from django.db import transaction

SEED_REGISTRY = [
    ("identity", "apps.identity.migrations.0003_seed_superuser_and_brand", "seed_identity", "reverse_identity"),
    ("rbac", "apps.rbac.migrations.0002_seed_groups_and_roles", "seed_rbac", "reverse_rbac"),
    ("mobile", "apps.mobile.migrations.0002_seed_app_config", "seed_mobile_config", "reverse_mobile_config"),
    ("core", "apps.core.migrations.0004_seed_periodic_tasks", "seed_periodic_tasks", "reverse_seed"),
]


class Command(BaseCommand):
    help = "Run all seed data functions for development bootstrapping."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Reverse all seeds before re-running")

    def handle(self, *args, **options):
        if options["reset"]:
            self.stdout.write("Reversing all seeds...")
            for app_label, module_path, _, reverse_fn_name in reversed(SEED_REGISTRY):
                self._run_seed(app_label, module_path, reverse_fn_name, action="reverse")
            self.stdout.write("")

        self.stdout.write("Running seeds...")
        for app_label, module_path, forward_fn_name, _ in SEED_REGISTRY:
            self._run_seed(app_label, module_path, forward_fn_name, action="forward")

        self.stdout.write(self.style.SUCCESS("\nSeed complete."))

    def _run_seed(self, app_label, module_path, fn_name, action):
        from importlib import import_module

        try:
            module = import_module(module_path)
            fn = getattr(module, fn_name)
            with transaction.atomic():
                fn(django_apps, None)
            self.stdout.write(self.style.SUCCESS(f"  [{action}] {app_label}: OK"))
        except Exception as e:
            self.stderr.write(self.style.ERROR(f"  [{action}] {app_label}: FAILED - {e}"))
