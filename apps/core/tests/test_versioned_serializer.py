"""Property tests for VersionedSerializerMixin.

Feature: wbs-08-mobile-web-api
"""
import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import RequestFactory
from hypothesis import given, settings
from hypothesis import strategies as st
from rest_framework import serializers

from apps.core.mixins import VersionedSerializerMixin


# Minimal serializer stubs for testing
class SerializerA(serializers.Serializer):
    name = serializers.CharField()


class SerializerB(serializers.Serializer):
    title = serializers.CharField()


class SerializerC(serializers.Serializer):
    value = serializers.IntegerField()


class FallbackSerializer(serializers.Serializer):
    default_field = serializers.CharField()


# Fake view using the mixin
class FakeVersionedView(VersionedSerializerMixin):
    serializer_class = FallbackSerializer
    versioned_serializers = {}

    def __init__(self, request, versioned_serializers_dict):
        self.request = request
        self.versioned_serializers = versioned_serializers_dict


# Strategy: version strings
version_strategy = st.from_regex(r"v[1-9][0-9]{0,2}", fullmatch=True)


# Feature: wbs-08-mobile-web-api, Property 3: VersionedSerializer Selection
class TestVersionedSerializerSelection:
    """Property 3: Generate version strings and verify correct serializer
    returned or fallback to serializer_class."""

    @settings(max_examples=100, deadline=None)
    @given(
        request_version=version_strategy,
        dict_versions=st.lists(version_strategy, min_size=1, max_size=5, unique=True),
    )
    def test_returns_mapped_serializer_or_fallback(self, request_version, dict_versions):
        """If version is in dict, return that serializer; otherwise fallback."""
        # Build versioned_serializers mapping each version to a unique serializer
        available_serializers = [SerializerA, SerializerB, SerializerC]
        versioned_map = {}
        for i, v in enumerate(dict_versions):
            versioned_map[v] = available_serializers[i % len(available_serializers)]

        factory = RequestFactory()
        request = factory.get("/api/test/")
        request.version = request_version

        view = FakeVersionedView(request, versioned_map)
        result = view.get_serializer_class()

        if request_version in versioned_map:
            assert result == versioned_map[request_version], (
                f"Expected {versioned_map[request_version].__name__} for version "
                f"'{request_version}', got {result.__name__}"
            )
        else:
            assert result == FallbackSerializer, (
                f"Expected FallbackSerializer for unmapped version "
                f"'{request_version}', got {result.__name__}"
            )

    @settings(max_examples=100, deadline=None)
    @given(version=version_strategy)
    def test_always_returns_fallback_when_empty_dict(self, version):
        """Empty versioned_serializers dict always returns fallback."""
        factory = RequestFactory()
        request = factory.get("/api/test/")
        request.version = version

        view = FakeVersionedView(request, {})
        result = view.get_serializer_class()
        assert result == FallbackSerializer

    def test_raises_when_versioned_serializers_none(self):
        """Raises ImproperlyConfigured when versioned_serializers is None."""
        factory = RequestFactory()
        request = factory.get("/api/test/")
        request.version = "v1"

        view = FakeVersionedView(request, None)
        view.versioned_serializers = None

        with pytest.raises(ImproperlyConfigured):
            view.get_serializer_class()

    def test_exact_version_match(self):
        """Returns the exact serializer for a known version."""
        factory = RequestFactory()
        request = factory.get("/api/test/")
        request.version = "v2"

        versioned_map = {"v1": SerializerA, "v2": SerializerB}
        view = FakeVersionedView(request, versioned_map)
        assert view.get_serializer_class() == SerializerB
