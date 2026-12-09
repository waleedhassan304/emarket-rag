"""Integration test for Django boot."""
import subprocess
import sys

import pytest


class TestDjangoBoot:
    """Verify Django boots correctly with all apps."""

    def test_manage_check_exits_zero(self):
        """Verify manage.py check exits 0."""
        result = subprocess.run(
            [sys.executable, "manage.py", "check"],
            capture_output=True,
            text=True,
            env={**__import__("os").environ, "SECRET_KEY": "test-key"},
            cwd=str(__import__("pathlib").Path(__file__).resolve().parent.parent.parent.parent),
        )
        assert result.returncode == 0, f"manage.py check failed: {result.stderr}"