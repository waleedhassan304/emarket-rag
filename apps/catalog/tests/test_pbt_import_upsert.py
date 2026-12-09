"""Property-based test for catalog import upsert by dedup tuple.

# Feature: catalog-batch-ingestion, Property 3: Import upsert by dedup tuple
# — for any sequence of valid import rows, processing a row whose
# (brand_account, outlet, external_key) tuple matches an existing record
# updates that record rather than creating a duplicate, so the count of
# records for a given tuple never exceeds one.

Validates: Requirements 2.1, 2.4
"""
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from hypothesis.extra.django import TestCase

from apps.catalog.models import Product
from apps.catalog.services import CatalogImportService
from apps.identity.models import BrandAccount, Outlet, User

# External keys drawn from a small pool so duplicate tuples occur frequently.
_KEY_POOL = ["SKU-A", "SKU-B", "SKU-C", "SKU-D"]

# Non-empty names/keys keep every generated row valid (Property 3 concerns
# valid rows only; per-row error isolation is Property 4).
_names = st.text(
    alphabet=st.characters(
        min_codepoint=32, max_codepoint=126, blacklist_characters="\r\n"
    ),
    min_size=1,
    max_size=40,
).map(lambda s: s.strip()).filter(lambda s: len(s) > 0)


def _row():
    return st.fixed_dictionaries(
        {"external_key": st.sampled_from(_KEY_POOL), "name": _names}
    )


class ImportUpsertByDedupTupleTest(TestCase):
    """Property 3: import + re-import never creates duplicate products."""

    @settings(
        max_examples=100,
        deadline=None,
        suppress_health_check=[HealthCheck.function_scoped_fixture],
    )
    @given(
        first_rows=st.lists(_row(), min_size=1, max_size=12),
        second_rows=st.lists(_row(), min_size=1, max_size=12),
    )
    def test_reimport_upserts_without_duplicates(self, first_rows, second_rows):
        # Fresh brand/outlet per example so the DB starts empty for the scope.
        brand = BrandAccount.objects.create(name="PBT Brand", slug="pbt-brand")
        outlet_user = User.objects.create_user(
            email="pbt-outlet@test.com",
            password="p",
            role=User.ROLE_OUTLET,
        )
        outlet = Outlet.objects.create(
            brand_account=brand,
            user=outlet_user,
            name="PBT Outlet",
            phone="555-0100",
            address="1 Test St",
        )
        service = CatalogImportService(brand, outlet)

        service.import_rows(first_rows)
        service.import_rows(second_rows)

        # Distinct external_keys across BOTH import passes for this scope.
        all_keys = {r["external_key"] for r in first_rows} | {
            r["external_key"] for r in second_rows
        }

        products = Product.objects.filter(brand_account=brand, outlet=outlet)

        # Final Product count equals the number of distinct external_keys.
        self.assertEqual(products.count(), len(all_keys))

        # Each dedup tuple holds at most one record (no duplicates).
        for key in all_keys:
            self.assertEqual(
                products.filter(external_key=key).count(),
                1,
                f"duplicate product created for external_key={key!r}",
            )

        # Each product's name reflects the LAST import that touched its key.
        last_name_by_key = {}
        for row in first_rows + second_rows:
            last_name_by_key[row["external_key"]] = row["name"]
        for product in products:
            self.assertEqual(
                product.name,
                last_name_by_key[product.external_key],
                f"name for {product.external_key!r} does not reflect last import",
            )
