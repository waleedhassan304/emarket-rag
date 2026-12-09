"""Property tests for DynamicFieldsMixin.

Feature: wbs-08-mobile-web-api
"""
import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from apps.core.mixins import DynamicFieldsMixin


# Sample serializer with known fields
class SampleSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    email = serializers.EmailField()
    age = serializers.IntegerField()
    status = serializers.CharField()


ALL_FIELDS = {"id", "name", "email", "age", "status"}


# View using DynamicFieldsMixin
class FakeDynamicView(DynamicFieldsMixin, ListAPIView):
    serializer_class = SampleSerializer

    def __init__(self, request):
        self.request = request
        self.format_kwarg = None
        self.kwargs = {}


def _make_drf_request(query_params=None):
    """Create a DRF Request object with query_params support."""
    factory = APIRequestFactory()
    url = "/api/test/"
    if query_params:
        url += "?" + "&".join(f"{k}={v}" for k, v in query_params.items())
    django_request = factory.get(url)
    drf_request = Request(django_request)
    drf_request.version = "v1"
    return drf_request


# Strategy: field name subsets from a known set
field_name_strategy = st.sampled_from(sorted(ALL_FIELDS))
field_subset_strategy = st.lists(field_name_strategy, min_size=0, max_size=5, unique=True)


# Feature: wbs-08-mobile-web-api, Property 23: Dynamic Field Selection
class TestDynamicFieldSelection:
    """Property 23: Generate random field subsets, verify intersection logic."""

    @settings(max_examples=100, deadline=None)
    @given(requested_fields=field_subset_strategy)
    def test_returns_intersection_of_requested_and_existing(self, requested_fields):
        """Response contains exactly the intersection of requested and existing fields."""
        fields_param = ",".join(requested_fields)

        request = _make_drf_request({"fields": fields_param} if fields_param else None)
        view = FakeDynamicView(request)
        serializer = view.get_serializer(instance={"id": 1, "name": "x", "email": "a@b.c", "age": 1, "status": "ok"})

        result_fields = set(serializer.fields.keys())
        expected = ALL_FIELDS & set(requested_fields)

        if requested_fields:
            assert result_fields == expected, (
                f"Expected fields {expected}, got {result_fields} "
                f"for requested={requested_fields}"
            )
        else:
            # Empty requested set → fields_param is empty string → returns all fields
            assert result_fields == ALL_FIELDS

    @settings(max_examples=100, deadline=None)
    @given(
        valid_fields=st.lists(field_name_strategy, min_size=1, max_size=3, unique=True),
        invalid_fields=st.lists(
            st.from_regex(r"zzz_[a-z]{3}", fullmatch=True),
            min_size=1,
            max_size=3,
            unique=True,
        ),
    )
    def test_ignores_invalid_fields_returns_valid_only(self, valid_fields, invalid_fields):
        """Invalid field names are ignored; only valid ones returned."""
        all_requested = valid_fields + invalid_fields
        fields_param = ",".join(all_requested)

        request = _make_drf_request({"fields": fields_param})
        view = FakeDynamicView(request)
        serializer = view.get_serializer(instance={"id": 1, "name": "x", "email": "a@b.c", "age": 1, "status": "ok"})

        result_fields = set(serializer.fields.keys())
        expected = ALL_FIELDS & set(valid_fields)
        assert result_fields == expected

    @settings(max_examples=100, deadline=None)
    @given(
        invalid_fields=st.lists(
            st.from_regex(r"zzz_[a-z]{3}", fullmatch=True),
            min_size=1,
            max_size=5,
            unique=True,
        ),
    )
    def test_empty_intersection_returns_no_fields(self, invalid_fields):
        """When all requested fields are invalid, serializer has no fields."""
        fields_param = ",".join(invalid_fields)

        request = _make_drf_request({"fields": fields_param})
        view = FakeDynamicView(request)
        serializer = view.get_serializer(instance={"id": 1, "name": "x", "email": "a@b.c", "age": 1, "status": "ok"})

        result_fields = set(serializer.fields.keys())
        assert result_fields == set(), f"Expected empty fields, got {result_fields}"

    def test_all_fields_when_param_absent(self):
        """All fields returned when ?fields param is absent."""
        request = _make_drf_request()
        view = FakeDynamicView(request)
        serializer = view.get_serializer(instance={"id": 1, "name": "x", "email": "a@b.c", "age": 1, "status": "ok"})

        assert set(serializer.fields.keys()) == ALL_FIELDS

    def test_all_fields_when_param_empty(self):
        """All fields returned when ?fields= is empty."""
        request = _make_drf_request({"fields": ""})
        view = FakeDynamicView(request)
        serializer = view.get_serializer(instance={"id": 1, "name": "x", "email": "a@b.c", "age": 1, "status": "ok"})

        assert set(serializer.fields.keys()) == ALL_FIELDS

    def test_all_fields_when_param_whitespace_only(self):
        """All fields returned when ?fields contains only whitespace."""
        request = _make_drf_request({"fields": "   "})
        view = FakeDynamicView(request)
        serializer = view.get_serializer(instance={"id": 1, "name": "x", "email": "a@b.c", "age": 1, "status": "ok"})

        assert set(serializer.fields.keys()) == ALL_FIELDS

    @settings(max_examples=100, deadline=None)
    @given(
        fields_with_spaces=st.lists(
            st.tuples(
                field_name_strategy,
                st.text(alphabet=" ", min_size=0, max_size=3),
                st.text(alphabet=" ", min_size=0, max_size=3),
            ),
            min_size=1,
            max_size=4,
            unique_by=lambda x: x[0],
        )
    )
    def test_whitespace_trimming(self, fields_with_spaces):
        """Field names are trimmed of leading/trailing whitespace."""
        # Build fields param with random whitespace padding
        padded = [f"{pre}{name}{post}" for name, pre, post in fields_with_spaces]
        fields_param = ",".join(padded)
        expected_names = {name for name, _, _ in fields_with_spaces}

        request = _make_drf_request({"fields": fields_param})
        view = FakeDynamicView(request)
        serializer = view.get_serializer(instance={"id": 1, "name": "x", "email": "a@b.c", "age": 1, "status": "ok"})

        result_fields = set(serializer.fields.keys())
        expected = ALL_FIELDS & expected_names
        assert result_fields == expected
