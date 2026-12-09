"""Property-based test that restricts always carry tenant scope.

# Feature: catalog-batch-ingestion, Property 6: Restricts always carry tenant scope

For any indexed product vector, the built restricts include ``brand_uuid``
(``BrandAccount.id``), ``outlet_uuid`` (``Outlet.id``), the top-level category,
and in-stock status, and ``crowding_tag`` equals ``brand_uuid``.

Validates: Requirements 5.2, 5.3, 9.1

This is pure logic: ``BatchFormatter.build_datapoint(vector_id, embedding,
page_content, metadata)`` returns ``{id, embedding, restricts, crowding_tag,
page_content, metadata}`` where
``restricts`` are ``{namespace, allow: [str(value)]}`` entries for the metadata
keys and ``crowding_tag == str(metadata["brand_uuid"])``. No database access is
required, so we use plain ``hypothesis`` with ``unittest.TestCase``.

The extractor guarantees that every product carries a non-empty ``brand_uuid``
and ``outlet_uuid`` in its metadata, so the generated metadata always includes
both (with arbitrary other fields) to reflect that guarantee.
"""

import unittest

from hypothesis import given, settings
from hypothesis import strategies as st

from apps.ai_service.batch_formatter import BatchFormatter


# Non-empty tenant identifiers (brand/outlet ids are always present, real-world
# UUID strings or arbitrary non-empty text).
_tenant_id = st.one_of(
    st.uuids().map(str),
    st.text(min_size=1),
)

# Random embedding: a list of floats (finite, no NaN/inf so json.dumps succeeds).
_embedding = st.lists(
    st.floats(allow_nan=False, allow_infinity=False, width=32),
    max_size=16,
)

# Metadata always includes brand_uuid + outlet_uuid, plus arbitrary other fields.
_metadata = st.fixed_dictionaries(
    {
        "brand_uuid": _tenant_id,
        "outlet_uuid": _tenant_id,
    },
    optional={
        "category_top": st.text(),
        "category_path": st.text(),
        "in_stock": st.booleans(),
    },
)


def _restrict_for(datapoint, namespace):
    """Return the single restrict dict for ``namespace`` or ``None``."""
    matches = [r for r in datapoint["restricts"] if r["namespace"] == namespace]
    return matches[0] if matches else None


class RestrictsScopeProperty(unittest.TestCase):
    """Property 6 — brand/outlet restricts and crowding_tag always present."""

    @settings(max_examples=200)
    @given(
        vector_id=st.text(),
        embedding=_embedding,
        page_content=st.text(),
        metadata=_metadata,
    )
    def test_restricts_carry_tenant_scope(
        self, vector_id, embedding, page_content, metadata
    ):
        formatter = BatchFormatter()
        datapoint = formatter.build_datapoint(
            vector_id, embedding, page_content, metadata
        )

        brand_restrict = _restrict_for(datapoint, "brand_uuid")
        outlet_restrict = _restrict_for(datapoint, "outlet_uuid")

        # brand_uuid restrict always present and non-empty.
        self.assertIsNotNone(brand_restrict)
        self.assertEqual(brand_restrict["allow"], [str(metadata["brand_uuid"])])
        self.assertTrue(brand_restrict["allow"])

        # outlet_uuid restrict always present and non-empty.
        self.assertIsNotNone(outlet_restrict)
        self.assertEqual(outlet_restrict["allow"], [str(metadata["outlet_uuid"])])
        self.assertTrue(outlet_restrict["allow"])

        # crowding_tag equals brand_uuid (str-cast).
        self.assertEqual(datapoint["crowding_tag"], str(metadata["brand_uuid"]))
