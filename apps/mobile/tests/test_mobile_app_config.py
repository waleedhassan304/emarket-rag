"""Property tests for MobileAppConfig.clean() — semver validation and ordering.

Feature: wbs-08-mobile-web-api, Property 19: Semver Validation and Ordering
**Validates: Requirements 13.3, 13.4, 13.5**
"""
import pytest
from django.core.exceptions import ValidationError
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.mobile.models import MobileAppConfig, SEMVER_RE

# Strategy: valid semver component (non-negative integer)
semver_component = st.integers(min_value=0, max_value=999)

# Strategy: valid semver strings
valid_semver = st.builds(
    lambda major, minor, patch: f"{major}.{minor}.{patch}",
    semver_component,
    semver_component,
    semver_component,
)

# Strategy: invalid semver strings (things that should NOT pass validation)
invalid_semver = st.one_of(
    st.text(min_size=0, max_size=20).filter(lambda s: not SEMVER_RE.match(s)),
    st.just(""),
    st.just("1.2"),
    st.just("1.2.3.4"),
    st.just("v1.0.0"),
    st.just("1.0.0-beta"),
    st.just("abc"),
    st.just("-1.0.0"),
    st.just("1.0"),
    st.just("1"),
)


# Feature: wbs-08-mobile-web-api, Property 19: Semver Validation and Ordering
class TestSemverValidationAndOrdering:
    """Property 19: MobileAppConfig.clean() accepts iff both versions are valid
    semver AND min_supported_version <= latest_version."""

    @settings(max_examples=100, deadline=None)
    @given(
        min_major=semver_component,
        min_minor=semver_component,
        min_patch=semver_component,
        latest_major=semver_component,
        latest_minor=semver_component,
        latest_patch=semver_component,
    )
    def test_clean_accepts_valid_semver_with_correct_ordering(
        self, min_major, min_minor, min_patch, latest_major, latest_minor, latest_patch
    ):
        """clean() accepts when both are valid semver and min <= latest."""
        min_ver = (min_major, min_minor, min_patch)
        latest_ver = (latest_major, latest_minor, latest_patch)

        config = MobileAppConfig(
            platform="ios",
            min_supported_version=f"{min_major}.{min_minor}.{min_patch}",
            latest_version=f"{latest_major}.{latest_minor}.{latest_patch}",
        )

        if min_ver <= latest_ver:
            # Should NOT raise
            config.clean()
        else:
            # min > latest — should raise ValidationError
            with pytest.raises(ValidationError):
                config.clean()

    @settings(max_examples=100, deadline=None)
    @given(invalid_version=invalid_semver, valid_version=valid_semver)
    def test_clean_rejects_invalid_min_version(self, invalid_version, valid_version):
        """clean() rejects when min_supported_version is not valid semver."""
        config = MobileAppConfig(
            platform="ios",
            min_supported_version=invalid_version,
            latest_version=valid_version,
        )
        with pytest.raises(ValidationError) as exc_info:
            config.clean()
        assert "min_supported_version" in exc_info.value.message_dict

    @settings(max_examples=100, deadline=None)
    @given(valid_version=valid_semver, invalid_version=invalid_semver)
    def test_clean_rejects_invalid_latest_version(self, valid_version, invalid_version):
        """clean() rejects when latest_version is not valid semver."""
        config = MobileAppConfig(
            platform="ios",
            min_supported_version=valid_version,
            latest_version=invalid_version,
        )
        with pytest.raises(ValidationError) as exc_info:
            config.clean()
        assert "latest_version" in exc_info.value.message_dict

    @settings(max_examples=100, deadline=None)
    @given(invalid_min=invalid_semver, invalid_latest=invalid_semver)
    def test_clean_rejects_both_invalid(self, invalid_min, invalid_latest):
        """clean() rejects when both versions are invalid semver."""
        config = MobileAppConfig(
            platform="ios",
            min_supported_version=invalid_min,
            latest_version=invalid_latest,
        )
        with pytest.raises(ValidationError):
            config.clean()
