"""Property-based tests for EnvelopePagination.

# Feature: wbs-06-swagger, Property 4: Paginated envelope structure
"""

from unittest.mock import MagicMock, patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.core.pagination import EnvelopePagination


@settings(max_examples=100)
@given(
    items=st.lists(
        st.dictionaries(
            keys=st.from_regex(r"[a-z]{1,10}", fullmatch=True),
            values=st.text(min_size=1, max_size=20),
            min_size=1,
            max_size=3,
        ),
        min_size=0,
        max_size=10,
    )
)
def test_paginated_envelope_structure(items):
    """Property 4: Paginated envelope structure.

    For any list of items paginated through EnvelopePagination, the response
    SHALL contain data as a list, meta as a dict with cursor/count/next/previous,
    and errors set to null.
    """
    paginator = EnvelopePagination()

    # Mock the paginator's internal state
    with patch.object(paginator, "get_next_link", return_value=None):
        with patch.object(paginator, "get_previous_link", return_value=None):
            response = paginator.get_paginated_response(items)

    data = response.data

    assert "data" in data
    assert "meta" in data
    assert "errors" in data
    assert data["data"] == items
    assert isinstance(data["meta"], dict)
    assert "cursor" in data["meta"]
    assert "count" in data["meta"]
    assert "next" in data["meta"]
    assert "previous" in data["meta"]
    assert data["errors"] is None
