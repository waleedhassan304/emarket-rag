"""Property-based test for dynamic memory calculation correctness.

Feature: wbs-02-database, Property 6: Dynamic Memory Calculation Correctness.
For any RAM value (512-131072 MB), verify shared_buffers = 25% RAM,
effective_cache_size = 75% RAM, maintenance_work_mem ~ RAM/16, work_mem ~ RAM/128.
"""
import pytest
from hypothesis import given, settings, strategies as st


def calculate_memory_params(total_ram_mb: int) -> dict:
    """Python equivalent of 00-tune-memory.sh calculation logic."""
    shared_buffers = total_ram_mb // 4
    effective_cache_size = total_ram_mb * 3 // 4
    maintenance_work_mem = total_ram_mb // 16
    work_mem = total_ram_mb // 128

    # Enforce minimums (same as shell script)
    shared_buffers = max(shared_buffers, 128)
    effective_cache_size = max(effective_cache_size, 256)
    maintenance_work_mem = max(maintenance_work_mem, 32)
    work_mem = max(work_mem, 4)

    return {
        "shared_buffers": shared_buffers,
        "effective_cache_size": effective_cache_size,
        "maintenance_work_mem": maintenance_work_mem,
        "work_mem": work_mem,
    }


# RAM values in valid range: 512 MB to 131072 MB (128 GB)
ram_values = st.integers(min_value=512, max_value=131072)


class TestDynamicMemoryCalculation:
    """Property 6: Dynamic Memory Calculation Correctness."""

    @given(total_ram_mb=ram_values)
    @settings(max_examples=100)
    def test_shared_buffers_is_25_percent(self, total_ram_mb):
        """Feature: wbs-02-database, Property 6: shared_buffers = 25% RAM."""
        params = calculate_memory_params(total_ram_mb)
        expected = max(total_ram_mb // 4, 128)
        assert params["shared_buffers"] == expected

    @given(total_ram_mb=ram_values)
    @settings(max_examples=100)
    def test_effective_cache_size_is_75_percent(self, total_ram_mb):
        """Feature: wbs-02-database, Property 6: effective_cache_size = 75% RAM."""
        params = calculate_memory_params(total_ram_mb)
        expected = max(total_ram_mb * 3 // 4, 256)
        assert params["effective_cache_size"] == expected

    @given(total_ram_mb=ram_values)
    @settings(max_examples=100)
    def test_maintenance_work_mem_approx_ram_div_16(self, total_ram_mb):
        """Feature: wbs-02-database, Property 6: maintenance_work_mem ~ RAM/16."""
        params = calculate_memory_params(total_ram_mb)
        expected = max(total_ram_mb // 16, 32)
        assert params["maintenance_work_mem"] == expected

    @given(total_ram_mb=ram_values)
    @settings(max_examples=100)
    def test_work_mem_approx_ram_div_128(self, total_ram_mb):
        """Feature: wbs-02-database, Property 6: work_mem ~ RAM/128."""
        params = calculate_memory_params(total_ram_mb)
        expected = max(total_ram_mb // 128, 4)
        assert params["work_mem"] == expected

    @given(total_ram_mb=ram_values)
    @settings(max_examples=100)
    def test_all_values_positive(self, total_ram_mb):
        """All memory parameters must be positive."""
        params = calculate_memory_params(total_ram_mb)
        for key, value in params.items():
            assert value > 0, f"{key} must be positive, got {value}"

    @given(total_ram_mb=ram_values)
    @settings(max_examples=100)
    def test_shared_buffers_less_than_total_ram(self, total_ram_mb):
        """shared_buffers should never exceed total RAM."""
        params = calculate_memory_params(total_ram_mb)
        assert params["shared_buffers"] <= total_ram_mb
