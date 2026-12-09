"""Unit tests for ``apps.ai_service.extractor.CatalogExtractor``.

Covers pure extraction logic (no external Vertex/GCS mocks needed):
- scoping (brand/outlet, in-stock only, soft-deleted excluded)
- embedding text content
- metadata keys/values (including flattened attributes)
- deterministic vector id stability

Validates Requirements 3.1, 3.2, 3.3, 3.4, 5.4.
"""

from django.test import TestCase

from apps.ai_service.extractor import CatalogExtractor
from apps.catalog.models import Category, Product
from apps.identity.models import BrandAccount, Outlet, User


class CatalogExtractorTests(TestCase):
    """Exercise CatalogExtractor scoping, text, metadata, and id derivation."""

    @classmethod
    def setUpTestData(cls):
        # --- Brand A + owner ---
        cls.brand_owner_a = User.objects.create_user(
            username="ownera", email="ownera@example.com", password="pw"
        )
        cls.brand_a = BrandAccount.objects.create(
            name="Brand A", slug="brand-a", owner=cls.brand_owner_a
        )

        # --- Brand B + owner (out-of-scope tenant) ---
        cls.brand_owner_b = User.objects.create_user(
            username="ownerb", email="ownerb@example.com", password="pw"
        )
        cls.brand_b = BrandAccount.objects.create(
            name="Brand B", slug="brand-b", owner=cls.brand_owner_b
        )

        # --- Outlets for Brand A (each Outlet needs its own OneToOne user) ---
        cls.outlet_a1 = cls._make_outlet(cls.brand_a, "a1")
        cls.outlet_a2 = cls._make_outlet(cls.brand_a, "a2")
        # --- Outlet for Brand B ---
        cls.outlet_b1 = cls._make_outlet(cls.brand_b, "b1")

        # --- Category tree for Brand A: Shoes > Sneakers ---
        cls.cat_shoes = Category.objects.create(
            brand_account=cls.brand_a, name="Shoes"
        )
        cls.cat_sneakers = Category.objects.create(
            brand_account=cls.brand_a, name="Sneakers", parent=cls.cat_shoes
        )

        # In-scope product: brand A, outlet a1, in stock, not deleted.
        cls.product_in_scope = Product.objects.create(
            brand_account=cls.brand_a,
            outlet=cls.outlet_a1,
            category=cls.cat_sneakers,
            name="Runner X",
            description="A fast running shoe",
            external_key="SKU-001",
            in_stock=True,
            attributes={"material": "mesh", "color": "red"},
        )

        # Same brand, different outlet (a2) — out of scope when outlet=a1.
        cls.product_other_outlet = Product.objects.create(
            brand_account=cls.brand_a,
            outlet=cls.outlet_a2,
            category=cls.cat_sneakers,
            name="Runner Y",
            description="Another shoe",
            external_key="SKU-002",
            in_stock=True,
            attributes={},
        )

        # Different brand — always out of scope for brand A.
        cls.product_other_brand = Product.objects.create(
            brand_account=cls.brand_b,
            outlet=cls.outlet_b1,
            category=None,
            name="Foreign Item",
            description="Belongs to brand B",
            external_key="SKU-003",
            in_stock=True,
            attributes={},
        )

        # Out of stock — must be excluded.
        cls.product_out_of_stock = Product.objects.create(
            brand_account=cls.brand_a,
            outlet=cls.outlet_a1,
            category=cls.cat_sneakers,
            name="Sold Out",
            description="No stock",
            external_key="SKU-004",
            in_stock=False,
            attributes={},
        )

        # Soft-deleted — must be excluded.
        cls.product_soft_deleted = Product.objects.create(
            brand_account=cls.brand_a,
            outlet=cls.outlet_a1,
            category=cls.cat_sneakers,
            name="Removed",
            description="Deleted product",
            external_key="SKU-005",
            in_stock=True,
            attributes={},
        )
        cls.product_soft_deleted.soft_delete()

    @staticmethod
    def _make_outlet(brand_account, suffix):
        """Create an Outlet with its required OneToOne outlet user."""
        outlet_user = User.objects.create_user(
            username=f"outlet_{brand_account.slug}_{suffix}",
            email=f"outlet_{brand_account.slug}_{suffix}@example.com",
            password="pw",
            role=User.ROLE_OUTLET,
        )
        return Outlet.objects.create(
            brand_account=brand_account,
            user=outlet_user,
            name=f"Outlet {suffix}",
            phone="+1000",
            address="123 St",
        )

    # ------------------------------------------------------------------
    # Scoping (Req 3.1, 3.4)
    # ------------------------------------------------------------------

    def test_get_queryset_scopes_to_brand_and_excludes_others(self):
        """Only in-stock, non-deleted products of the brand are returned."""
        extractor = CatalogExtractor(self.brand_a)
        qs = extractor.get_queryset()
        ids = set(qs.values_list("id", flat=True))

        # In scope: both outlets of brand A, in stock, not deleted.
        self.assertIn(self.product_in_scope.id, ids)
        self.assertIn(self.product_other_outlet.id, ids)
        # Out of scope: other brand, out of stock, soft-deleted.
        self.assertNotIn(self.product_other_brand.id, ids)
        self.assertNotIn(self.product_out_of_stock.id, ids)
        self.assertNotIn(self.product_soft_deleted.id, ids)

    def test_get_queryset_scopes_to_outlet_when_provided(self):
        """Passing an outlet narrows results to that outlet only."""
        extractor = CatalogExtractor(self.brand_a, outlet=self.outlet_a1)
        ids = set(extractor.get_queryset().values_list("id", flat=True))

        self.assertEqual(ids, {self.product_in_scope.id})
        self.assertNotIn(self.product_other_outlet.id, ids)

    def test_extract_yields_only_in_scope_products(self):
        """extract() yields records only for in-scope products."""
        extractor = CatalogExtractor(self.brand_a, outlet=self.outlet_a1)
        records = list(extractor.extract())

        self.assertEqual(len(records), 1)
        vector_id, text, metadata = records[0]
        self.assertEqual(metadata["external_key"], "SKU-001")

    # ------------------------------------------------------------------
    # Embedding text content (Req 3.2, 3.3)
    # ------------------------------------------------------------------

    def test_embedding_text_content(self):
        """Text is name, description, category_path, then flattened attributes."""
        extractor = CatalogExtractor(self.brand_a, outlet=self.outlet_a1)
        _, text, _ = next(iter(extractor.extract()))

        lines = text.split("\n")
        self.assertEqual(lines[0], "Runner X")
        self.assertEqual(lines[1], "A fast running shoe")
        self.assertEqual(lines[2], "Shoes > Sneakers")
        # Flattened attributes appear as "key: value" lines.
        self.assertIn("material: mesh", lines)
        self.assertIn("color: red", lines)

    def test_embedding_text_empty_category_path_when_no_category(self):
        """A product with no category yields an empty category_path line."""
        extractor = CatalogExtractor(self.brand_b, outlet=self.outlet_b1)
        _, text, _ = next(iter(extractor.extract()))

        lines = text.split("\n")
        self.assertEqual(lines[0], "Foreign Item")
        self.assertEqual(lines[2], "")  # empty category_path

    # ------------------------------------------------------------------
    # Metadata (Req 3.3, 5.4)
    # ------------------------------------------------------------------

    def test_metadata_keys_and_values(self):
        """Metadata carries scope, category, stock, and flattened attributes."""
        extractor = CatalogExtractor(self.brand_a, outlet=self.outlet_a1)
        _, _, metadata = next(iter(extractor.extract()))

        self.assertEqual(metadata["brand_uuid"], str(self.brand_a.id))
        self.assertEqual(metadata["outlet_uuid"], str(self.outlet_a1.id))
        self.assertEqual(metadata["external_key"], "SKU-001")
        self.assertEqual(metadata["name"], "Runner X")
        self.assertEqual(metadata["category_path"], "Shoes > Sneakers")
        self.assertEqual(metadata["category_top"], "Shoes")
        self.assertTrue(metadata["in_stock"])
        # Flattened attributes namespaced with attr_ prefix.
        self.assertEqual(metadata["attr_material"], "mesh")
        self.assertEqual(metadata["attr_color"], "red")

    def test_metadata_excludes_pii_and_only_catalog_keys(self):
        """Metadata contains only expected catalog keys (no consumer PII)."""
        extractor = CatalogExtractor(self.brand_a, outlet=self.outlet_a1)
        _, _, metadata = next(iter(extractor.extract()))

        expected_keys = {
            # Brand fields.
            "brand_uuid",
            "brand_name",
            "brand_slug",
            # Outlet fields.
            "outlet_uuid",
            "outlet_name",
            "outlet_phone",
            "outlet_address",
            "outlet_operating_hours",
            "outlet_tax_id",
            "outlet_registration_id",
            # Category fields.
            "category_top",
            "category_path",
            "category_name",
            "category_chain",
            # Product fields.
            "external_key",
            "name",
            "description",
            "in_stock",
            "updated_at",
            # Flattened free-form attributes.
            "attr_material",
            "attr_color",
        }
        self.assertEqual(set(metadata.keys()), expected_keys)

    # ------------------------------------------------------------------
    # Deterministic id (Req 5.4)
    # ------------------------------------------------------------------

    def test_build_id_format(self):
        """build_id joins brand:outlet:external_key."""
        vector_id = CatalogExtractor.build_id("brand-x", "outlet-y", "SKU-001")
        self.assertEqual(vector_id, "brand-x:outlet-y:SKU-001")

    def test_deterministic_id_stable_across_calls(self):
        """Re-extracting the same product produces an identical vector id."""
        extractor = CatalogExtractor(self.brand_a, outlet=self.outlet_a1)

        id_first, _, _ = next(iter(extractor.extract()))
        id_second, _, _ = next(iter(extractor.extract()))

        self.assertEqual(id_first, id_second)
        expected = f"{self.brand_a.id}:{self.outlet_a1.id}:SKU-001"
        self.assertEqual(id_first, expected)
