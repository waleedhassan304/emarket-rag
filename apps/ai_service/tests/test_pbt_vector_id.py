"""Property-based test for the deterministic idempotent vector id.

# Feature: catalog-batch-ingestion, Property 5: Deterministic idempotent vector id

For any product, the derived vector id is a deterministic function of
``(brand_account, outlet, external_key)``, so re-indexing the same product with
unchanged content produces the identical id (idempotent upsert).

Validates: Requirements 5.4, 6.3

This is pure logic: ``CatalogExtractor.build_id`` joins the three components
with ``":"`` and returns ``f"{brand_uuid}:{outlet_uuid}:{external_key}"``. No
database access is required, so we use plain ``hypothesis`` with
``unittest.TestCase``.

Strategy constraint (injectivity): because the three components are joined by
``":"``, allowing ``":"`` inside a component would create collisions
(e.g. ``("a:b", "c", "d")`` vs ``("a", "b:c", "d")`` both yield ``"a:b:c:d"``).
To make the injectivity property well-defined we constrain each component to
strings that contain no ``":"``. This reflects reality: brand/outlet ids are
UUIDs and ``external_key`` values do not contain ``":"`` in practice. The design
(Vector ID & Restricts scheme) specifies the plain ``":"``-joined form, so we
follow it and only restrict the generated input space.
"""

import unittest

from hypothesis import given, settings
from hypothesis import strategies as st

from apps.ai_service.extractor import CatalogExtractor


# Component strings without ':' so the joined id is unambiguous / injective.
# Mixes arbitrary colon-free text with stringified UUIDs (the real-world shape).
_component = st.one_of(
    st.text(alphabet=st.characters(blacklist_characters=":")),
    st.uuids().map(str),
)

# A full (brand_uuid, outlet_uuid, external_key) tuple.
_id_tuple = st.tuples(_component, _component, _component)


class DeterministicVectorIdProperty(unittest.TestCase):
    """Property 5 — vector id is deterministic and injective on its inputs."""

    @settings(max_examples=200)
    @given(brand_uuid=_component, outlet_uuid=_component, external_key=_component)
    def test_determinism(self, brand_uuid, outlet_uuid, external_key):
        """Same inputs -> same id across repeated calls."""
        first = CatalogExtractor.build_id(brand_uuid, outlet_uuid, external_key)
        second = CatalogExtractor.build_id(brand_uuid, outlet_uuid, external_key)
        self.assertEqual(first, second)

    @settings(max_examples=200)
    @given(a=_id_tuple, b=_id_tuple)
    def test_injectivity(self, a, b):
        """Distinct input tuples -> distinct ids (components have no ':')."""
        id_a = CatalogExtractor.build_id(*a)
        id_b = CatalogExtractor.build_id(*b)
        if a == b:
            self.assertEqual(id_a, id_b)
        else:
            self.assertNotEqual(id_a, id_b)
