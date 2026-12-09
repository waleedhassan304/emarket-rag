"""Unit tests for seed_data management command."""
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import call_command


@pytest.mark.django_db
class TestSeedDataCommand:
    """Test seed_data management command."""

    def test_runs_all_seeds_in_order(self):
        out = StringIO()
        call_command("seed_data", stdout=out)
        output = out.getvalue()
        assert "[forward] identity: OK" in output
        assert "[forward] rbac: OK" in output
        assert "[forward] mobile: OK" in output
        assert "Seed complete." in output

    def test_reset_reverses_then_reruns(self):
        out = StringIO()
        # Run once first
        call_command("seed_data", stdout=out)
        # Now reset
        out = StringIO()
        call_command("seed_data", "--reset", stdout=out)
        output = out.getvalue()
        assert "[reverse]" in output
        assert "[forward]" in output
        assert "Seed complete." in output

    def test_continues_when_one_seed_fails(self):
        out = StringIO()
        err = StringIO()
        import importlib
        module = importlib.import_module("apps.rbac.migrations.0002_seed_groups_and_roles")
        with patch.object(module, "seed_rbac", side_effect=RuntimeError("boom")):
            call_command("seed_data", stdout=out, stderr=err)
        output = out.getvalue()
        err_output = err.getvalue()
        # rbac failed
        assert "rbac: FAILED" in err_output
        # but mobile still ran
        assert "[forward] mobile: OK" in output

    def test_output_includes_per_app_status(self):
        out = StringIO()
        call_command("seed_data", stdout=out)
        output = out.getvalue()
        assert "identity" in output
        assert "rbac" in output
        assert "mobile" in output
        assert "core" in output
