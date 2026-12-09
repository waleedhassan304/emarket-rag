"""Unit tests for the portal -> ai_service batch item adapter."""
from django.test import TestCase

from apps.ai_service.serializers import BatchEmbedRequestSerializer
from apps.brand_portal_ui.adapters import product_rows_to_batch_items
from apps.rbac.tests.factories import BrandAccountFactory


class ProductRowsToBatchItemsTests(TestCase):
    """Cover the {id, text, metadata} shape produced by the adapter."""

    def setUp(self):
        self.brand_account = BrandAccountFactory()

    def _row(self, **overrides):
        row = {
            "name": "Cold Brew",
            "description": "Smooth and bold",
            "category_path": "Beverages > Coffee > Cold Brew",
            "external_key": "SKU-1",
            "in_stock": True,
            "attributes": "size: 12oz\nroast: dark",
        }
        row.update(overrides)
        return row

    def test_returns_id_text_metadata_shape(self):
        items = product_rows_to_batch_items(self.brand_account, [self._row()])

        self.assertEqual(len(items), 1)
        self.assertEqual(set(items[0].keys()), {"id", "text", "metadata"})

    def test_id_is_brand_prefixed(self):
        items = product_rows_to_batch_items(self.brand_account, [self._row()])

        self.assertEqual(items[0]["id"], f"{self.brand_account.id}:SKU-1")

    def test_text_is_newline_joined_fields_then_attribute_lines(self):
        items = product_rows_to_batch_items(self.brand_account, [self._row()])

        expected = "\n".join(
            [
                "Cold Brew",
                "Smooth and bold",
                "Beverages > Coffee > Cold Brew",
                "size: 12oz",
                "roast: dark",
            ]
        )
        self.assertEqual(items[0]["text"], expected)

    def test_metadata_contains_expected_keys_and_values(self):
        items = product_rows_to_batch_items(self.brand_account, [self._row()])
        metadata = items[0]["metadata"]

        self.assertEqual(
            set(metadata.keys()),
            {"brand_uuid", "category_top", "category_path", "in_stock", "external_key"},
        )
        self.assertEqual(metadata["brand_uuid"], str(self.brand_account.id))
        self.assertEqual(metadata["category_top"], "Beverages")
        self.assertEqual(metadata["category_path"], "Beverages > Coffee > Cold Brew")
        self.assertIs(metadata["in_stock"], True)
        self.assertEqual(metadata["external_key"], "SKU-1")

    def test_in_stock_coerced_to_bool(self):
        items = product_rows_to_batch_items(
            self.brand_account, [self._row(in_stock="")]
        )

        self.assertIs(items[0]["metadata"]["in_stock"], False)

    def test_attributes_freeform_text_parses_to_dict(self):
        items = product_rows_to_batch_items(
            self.brand_account,
            [self._row(attributes="size: 12oz\nblank line without colon\nroast: dark")],
        )

        text_lines = items[0]["text"].splitlines()
        self.assertIn("size: 12oz", text_lines)
        self.assertIn("roast: dark", text_lines)
        # Lines without a ``:`` separator are dropped.
        self.assertNotIn("blank line without colon", text_lines)

    def test_attributes_dict_passes_through(self):
        items = product_rows_to_batch_items(
            self.brand_account,
            [self._row(attributes={"size": "12oz", "roast": "dark"})],
        )

        text_lines = items[0]["text"].splitlines()
        self.assertIn("size: 12oz", text_lines)
        self.assertIn("roast: dark", text_lines)

    def test_output_passes_batch_embed_request_serializer(self):
        items = product_rows_to_batch_items(
            self.brand_account,
            [self._row(external_key="SKU-1"), self._row(external_key="SKU-2")],
        )

        serializer = BatchEmbedRequestSerializer(data={"items": items})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(len(serializer.validated_data["items"]), 2)
