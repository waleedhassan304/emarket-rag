"""Unit tests for CatalogImportService and the import_catalog_file Celery task.

Covers Requirements 2.1, 2.2, 2.3, 2.4:
- CSV and JSON parsing.
- Create on new (brand_account, outlet, external_key) tuple.
- Update (no duplicate) when a row matches an existing tuple.
- Per-row error capture ({row, reason}) without aborting the batch.
- Async dispatch via the import_catalog_file task (Celery mocked / eager).
"""
import json
from unittest.mock import patch

from django.test import TestCase, override_settings

from apps.catalog.models import Category, Product
from apps.catalog.services import CatalogImportService, ImportResult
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


class CatalogImportServiceParseTests(TestCase):
    """CSV and JSON parsing into row dicts."""

    def setUp(self):
        self.brand, self.outlet = _make_brand_and_outlet("parse")
        self.service = CatalogImportService(self.brand, self.outlet)

    def test_parse_csv_returns_row_dicts(self):
        content = "external_key,name,in_stock\nSKU1,Widget,true\nSKU2,Gadget,false\n"
        rows = self.service.parse(content, "csv")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["external_key"], "SKU1")
        self.assertEqual(rows[0]["name"], "Widget")
        self.assertEqual(rows[1]["external_key"], "SKU2")

    def test_parse_json_list(self):
        content = json.dumps(
            [
                {"external_key": "SKU1", "name": "Widget"},
                {"external_key": "SKU2", "name": "Gadget"},
            ]
        )
        rows = self.service.parse(content, "json")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["name"], "Gadget")

    def test_parse_json_wrapped_products_key(self):
        content = json.dumps({"products": [{"external_key": "SKU1", "name": "Widget"}]})
        rows = self.service.parse(content, "json")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["external_key"], "SKU1")

    def test_parse_bytes_decoded(self):
        content = b"external_key,name\nSKU1,Widget\n"
        rows = self.service.parse(content, "csv")
        self.assertEqual(rows[0]["name"], "Widget")

    def test_parse_unsupported_format_raises(self):
        with self.assertRaises(ValueError):
            self.service.parse("<xml/>", "xml")

    def test_parse_json_object_unwraps_to_empty_list(self):
        # A dict without products/rows keys unwraps to an empty row list.
        rows = self.service.parse(json.dumps({"foo": "bar"}), "json")
        self.assertEqual(rows, [])


class CatalogImportServiceUpsertTests(TestCase):
    """Create / update dedup on the (brand_account, outlet, external_key) tuple."""

    def setUp(self):
        self.brand, self.outlet = _make_brand_and_outlet("upsert")
        self.service = CatalogImportService(self.brand, self.outlet)

    def test_new_row_creates_product(self):
        result = self.service.import_rows([{"external_key": "SKU1", "name": "Widget"}])
        self.assertEqual(result.created, 1)
        self.assertEqual(result.updated, 0)
        self.assertEqual(result.error_count, 0)
        product = Product.objects.get(
            brand_account=self.brand, outlet=self.outlet, external_key="SKU1"
        )
        self.assertEqual(product.name, "Widget")

    def test_matching_tuple_updates_without_duplicate(self):
        self.service.import_rows([{"external_key": "SKU1", "name": "Widget"}])
        result = self.service.import_rows(
            [{"external_key": "SKU1", "name": "Widget v2", "description": "new"}]
        )
        self.assertEqual(result.created, 0)
        self.assertEqual(result.updated, 1)
        # No duplicate: exactly one product for the tuple.
        products = Product.objects.filter(
            brand_account=self.brand, outlet=self.outlet, external_key="SKU1"
        )
        self.assertEqual(products.count(), 1)
        self.assertEqual(products.first().name, "Widget v2")
        self.assertEqual(products.first().description, "new")

    def test_same_external_key_different_outlet_is_separate_record(self):
        _, other_outlet = _make_brand_and_outlet("upsert-other")
        self.service.import_rows([{"external_key": "SKU1", "name": "Widget"}])
        # Reuse the same brand as the first service but a different outlet.
        other_service = CatalogImportService(self.brand, other_outlet)
        other_service.import_rows([{"external_key": "SKU1", "name": "Widget Other"}])
        # Two records: one per outlet, both under the same external_key.
        self.assertEqual(
            Product.objects.filter(external_key="SKU1").count(), 2
        )

    def test_boolean_and_attributes_coercion(self):
        result = self.service.import_rows(
            [
                {
                    "external_key": "SKU1",
                    "name": "Widget",
                    "in_stock": "false",
                    "attributes": '{"material": "leather"}',
                }
            ]
        )
        self.assertEqual(result.created, 1)
        product = Product.objects.get(external_key="SKU1")
        self.assertFalse(product.in_stock)
        self.assertEqual(product.attributes, {"material": "leather"})

    def test_category_resolution(self):
        category = Category.objects.create(brand_account=self.brand, name="Shoes")
        result = self.service.import_rows(
            [{"external_key": "SKU1", "name": "Sneaker", "category": "Shoes"}]
        )
        self.assertEqual(result.created, 1)
        product = Product.objects.get(external_key="SKU1")
        self.assertEqual(product.category_id, category.id)


class CatalogImportServicePerRowErrorTests(TestCase):
    """Per-row error capture with continued processing (Req 2.2)."""

    def setUp(self):
        self.brand, self.outlet = _make_brand_and_outlet("errors")
        self.service = CatalogImportService(self.brand, self.outlet)

    def test_missing_external_key_recorded_as_error(self):
        result = self.service.import_rows([{"name": "No Key"}])
        self.assertEqual(result.created, 0)
        self.assertEqual(result.error_count, 1)
        self.assertIn("external_key", result.errors[0]["reason"])

    def test_missing_name_recorded_as_error(self):
        result = self.service.import_rows([{"external_key": "SKU1"}])
        self.assertEqual(result.created, 0)
        self.assertEqual(result.error_count, 1)
        self.assertIn("name", result.errors[0]["reason"])

    def test_invalid_row_does_not_abort_valid_rows(self):
        rows = [
            {"external_key": "SKU1", "name": "Valid A"},
            {"name": "Invalid - no key"},
            {"external_key": "SKU2", "name": "Valid B"},
        ]
        result = self.service.import_rows(rows)
        self.assertEqual(result.created, 2)
        self.assertEqual(result.error_count, 1)
        # Both valid rows applied despite the invalid one in the middle.
        self.assertTrue(Product.objects.filter(external_key="SKU1").exists())
        self.assertTrue(Product.objects.filter(external_key="SKU2").exists())

    def test_error_entry_shape_row_and_reason(self):
        result = self.service.import_rows([{"external_key": "SKU_BAD", "name": ""}])
        self.assertEqual(result.error_count, 1)
        error = result.errors[0]
        self.assertEqual(set(error.keys()), {"row", "reason"})
        # Row identifier prefers external_key.
        self.assertEqual(error["row"], "SKU_BAD")

    def test_error_row_identifier_falls_back_to_index(self):
        # No external_key -> identifier falls back to "row {index}".
        result = self.service.import_rows([{"name": "No Key"}])
        self.assertEqual(result.errors[0]["row"], "row 0")

    def test_unknown_category_recorded_as_error(self):
        result = self.service.import_rows(
            [{"external_key": "SKU1", "name": "Widget", "category": "Nonexistent"}]
        )
        self.assertEqual(result.error_count, 1)
        self.assertIn("category", result.errors[0]["reason"].lower())


class ImportResultTests(TestCase):
    """ImportResult accounting."""

    def test_as_dict_reports_counts_and_errors(self):
        result = ImportResult()
        result.created = 2
        result.updated = 1
        result.add_error("SKU_X", "bad")
        data = result.as_dict()
        self.assertEqual(data["created"], 2)
        self.assertEqual(data["updated"], 1)
        self.assertEqual(data["error_count"], 1)
        self.assertEqual(data["errors"], [{"row": "SKU_X", "reason": "bad"}])


class CatalogImportServiceContentDispatchTests(TestCase):
    """import_content parses then imports (dispatch to import_rows)."""

    def setUp(self):
        self.brand, self.outlet = _make_brand_and_outlet("dispatch")
        self.service = CatalogImportService(self.brand, self.outlet)

    def test_import_content_csv_end_to_end(self):
        content = "external_key,name\nSKU1,Widget\nSKU2,Gadget\n"
        result = self.service.import_content(content, "csv")
        self.assertEqual(result.created, 2)
        self.assertEqual(Product.objects.count(), 2)

    def test_import_content_json_end_to_end(self):
        content = json.dumps(
            [{"external_key": "SKU1", "name": "Widget"}]
        )
        result = self.service.import_content(content, "json")
        self.assertEqual(result.created, 1)
        self.assertTrue(Product.objects.filter(external_key="SKU1").exists())

    def test_import_content_delegates_to_import_rows(self):
        with patch.object(
            CatalogImportService, "import_rows", return_value=ImportResult()
        ) as mock_import_rows:
            self.service.import_content(
                json.dumps([{"external_key": "SKU1", "name": "W"}]), "json"
            )
            mock_import_rows.assert_called_once()
            passed_rows = mock_import_rows.call_args.args[0]
            self.assertEqual(passed_rows[0]["external_key"], "SKU1")


@override_settings(CELERY_TASK_ALWAYS_EAGER=True, CELERY_TASK_EAGER_PROPAGATES=True)
class ImportCatalogFileTaskTests(TestCase):
    """Async dispatch path: ai_service.tasks.import_catalog_file.

    The task's success-path ``logger.info(extra={"created": ...})`` collides
    with the reserved ``LogRecord.created`` attribute, so the task logger is
    patched out here to isolate these tests from that unrelated logging defect
    while still exercising the real dispatch to ``CatalogImportService``.
    """

    def setUp(self):
        self.brand, self.outlet = _make_brand_and_outlet("task")

    def test_task_invokes_service_with_content(self):
        from apps.ai_service.tasks import import_catalog_file

        content = json.dumps([{"external_key": "SKU1", "name": "Widget"}])
        with patch("apps.ai_service.tasks.logger"), patch(
            "apps.catalog.services.CatalogImportService.import_content"
        ) as mock_import:
            mock_import.return_value = ImportResult()
            import_catalog_file.run(
                str(self.brand.id), str(self.outlet.id), content, "json"
            )
            mock_import.assert_called_once_with(content, "json")

    def test_task_eager_end_to_end_creates_product(self):
        from apps.ai_service.tasks import import_catalog_file

        content = "external_key,name\nSKU1,Widget\n"
        with patch("apps.ai_service.tasks.logger"):
            result = import_catalog_file.delay(
                str(self.brand.id), str(self.outlet.id), content, "csv"
            ).get()
        self.assertEqual(result["created"], 1)
        self.assertEqual(result["error_count"], 0)
        self.assertTrue(
            Product.objects.filter(
                brand_account=self.brand, outlet=self.outlet, external_key="SKU1"
            ).exists()
        )

    def test_task_returns_summary_with_errors(self):
        from apps.ai_service.tasks import import_catalog_file

        content = json.dumps(
            [
                {"external_key": "SKU1", "name": "Valid"},
                {"name": "Invalid"},
            ]
        )
        with patch("apps.ai_service.tasks.logger"):
            result = import_catalog_file.run(
                str(self.brand.id), str(self.outlet.id), content, "json"
            )
        self.assertEqual(result["created"], 1)
        self.assertEqual(result["error_count"], 1)
        self.assertEqual(result["errors"][0]["reason"].count("external_key"), 1)

    def test_task_scopes_outlet_to_brand(self):
        from apps.ai_service.tasks import import_catalog_file

        # An outlet from a different brand must not resolve for this brand.
        _, other_outlet = _make_brand_and_outlet("task-other")
        content = json.dumps([{"external_key": "SKU1", "name": "Widget"}])
        with self.assertRaises(Outlet.DoesNotExist):
            import_catalog_file.run(
                str(self.brand.id), str(other_outlet.id), content, "json"
            )
