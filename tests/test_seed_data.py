"""Property-based test for seed data idempotency.

Feature: wbs-02-database, Property 7: Seed Data Idempotency.
Running seed_data twice produces the same database state as running it once.
"""
import pytest
from io import StringIO

from django.core.management import call_command
from django.contrib.auth import get_user_model

User = get_user_model()


@pytest.mark.django_db(transaction=True)
class TestSeedDataIdempotency:
    """Property 7: Seed Data Idempotency."""

    def test_seed_creates_users(self):
        """Feature: wbs-02-database, Property 7: First run creates records."""
        out = StringIO()
        call_command("seed_data", stdout=out)

        assert User.objects.count() >= 3
        assert "Seed complete" in out.getvalue()

    def test_seed_idempotent_no_duplicates(self):
        """Feature: wbs-02-database, Property 7: Second run creates no duplicates."""
        out1 = StringIO()
        call_command("seed_data", stdout=out1)
        count_after_first = User.objects.count()

        out2 = StringIO()
        call_command("seed_data", stdout=out2)
        count_after_second = User.objects.count()

        assert count_after_first == count_after_second
        assert "identity: OK" in out2.getvalue()

    def test_seed_output_summary(self):
        """Seed command outputs a creation summary."""
        out = StringIO()
        call_command("seed_data", stdout=out)
        output = out.getvalue()
        assert "Seed complete" in output
        assert "identity" in output
