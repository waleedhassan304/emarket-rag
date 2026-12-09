"""Property-based test for per-row import error isolation.

# Feature: catalog-batch-ingestion, Property 4: Per-row import error isolation
# For any import batch containing a mix of valid and invalid rows, every valid
# row is applied and every invalid row produces a recorded per-row error, and
# no invalid row aborts processing of the remaining rows.

**Validates: Requirements 2.2**
"""
from hypothesis import HealthCheck, given, settings, strategies as st
from hypothesis.extra.django import TestCase

from apps.catalog.models import Product
from apps.catalog.services import CatalogImportService
from apps.identity.models import BrandAccount, Outlet, User


def _make_brand_and_outlet(prefix):
    """Create a BrandAccount + Outlet fixture pair with unique-ish names."""
    brand = BrandAccount.objects.create(name=f"{prefix} Brand", slug=f"{prefix}-brand")
    outlet_user = User.objects.create_user(
        email=f"{prefix}-outlet@test.com",
        password="p",
        role=User.ROLE_OUTLET,
    )
    outlet = Outlet.objects.create(
        brand_account=brand,
        user=outlet_user,
        name=f"{prefix} Outlet",
        phone="555-0100",
        address="1 Test St",
    )
    return brand, outlet


# Non-empty text for names/keys: avoid whitespace-only values, which the
# service treats as missing (it .strip()s external_key and name).
_non_blank_text = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=1,
    max_size=20,
).filter(lambda s: s.strip() != "")


@st.composite
def _mixed_batch(draw):
    """Generate a shuffled batch mixing distinct-key valid rows and invalid rows.

    Valid rows have a non-empty, batch-unique ``external_key`` and a non-empty
    ``name``. Invalid rows are missing ``name`` or missing ``external_key`` (the
    two validity rules in CatalogImportService._validate_row).

    Returns ``(rows, valid_keys, invalid_count)`` where ``valid_keys`` is the set
    of distinct external_keys carried by the valid rows.
    """
    # Distinct valid keys keep created count deterministic (all first-time creates).
    valid_keys = draw(
        st.lists(_non_blank_text, min_size=0, max_size=8, unique=True)
    )
    valid_rows = [
        {"external_key": key, "name": draw(_non_blank_text)} for key in valid_keys
    ]

    # Invalid rows: missing name, or missing external_key (or both).
    def _invalid_row():
        kind = draw(st.integers(min_value=0, max_value=2))
        if kind == 0:  # missing name
            return {"external_key": draw(_non_blank_text)}
        if kind == 1:  # missing external_key
            return {"name": draw(_non_blank_text)}
        return {}  # missing both

    invalid_count = draw(st.integers(min_value=0, max_value=8))
    invalid_rows = [_invalid_row() for _ in range(invalid_count)]

    rows = valid_rows + invalid_rows
    rows = draw(st.permutations(rows))
    return rows, set(valid_keys), invalid_count


class ImportErrorIsolationPropertyTests(TestCase):
    """Property 4: valid rows applied, invalid rows recorded, batch not aborted."""

    @settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(batch=_mixed_batch())
    def test_per_row_error_isolation(self, batch):
        rows, valid_keys, invalid_count = batch

        brand, outlet = _make_brand_and_outlet("pbt-iso")
        service = CatalogImportService(brand, outlet)

        result = service.import_rows(rows)

        # Every distinct valid row is a first-time create.
        self.assertEqual(result.created, len(valid_keys))
        self.assertEqual(result.updated, 0)
        # created + updated == number of (distinct) valid rows.
        self.assertEqual(result.created + result.updated, len(valid_keys))

        # Every invalid row is recorded as a per-row error.
        self.assertEqual(result.error_count, invalid_count)

        # No valid row is lost because of an invalid one: each valid key exists
        # as a Product within this brand/outlet scope.
        for key in valid_keys:
            self.assertTrue(
                Product.objects.filter(
                    brand_account=brand, outlet=outlet, external_key=key
                ).exists()
            )
        # And the scope holds exactly the valid products (no extras from bad rows).
        self.assertEqual(
            Product.objects.filter(brand_account=brand, outlet=outlet).count(),
            len(valid_keys),
        )
