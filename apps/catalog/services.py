"""Catalog bulk import service.

Parses CSV/JSON catalog rows, validates each row, and upserts on the
``(brand_account, outlet, external_key)`` dedup tuple. Per-row errors are
collected (row identifier + reason) without aborting the rest of the batch.
"""
import csv
import io
import json
import logging

from django.db import transaction

from apps.catalog.models import Category, Product

logger = logging.getLogger(__name__)

_TRUE_VALUES = {"1", "true", "t", "yes", "y"}
_FALSE_VALUES = {"0", "false", "f", "no", "n"}


class ImportResult:
    """Outcome of an import batch.

    ``created``/``updated`` count applied rows; ``errors`` holds one entry per
    rejected row as ``{"row": <identifier>, "reason": <str>}``.
    """

    def __init__(self):
        self.created = 0
        self.updated = 0
        self.errors = []

    def add_error(self, row_id, reason):
        self.errors.append({"row": row_id, "reason": str(reason)})

    @property
    def error_count(self):
        return len(self.errors)

    def as_dict(self):
        return {
            "created": self.created,
            "updated": self.updated,
            "error_count": self.error_count,
            "errors": self.errors,
        }


class CatalogImportService:
    """Parse and upsert catalog rows for a single brand_account + outlet scope."""

    def __init__(self, brand_account, outlet):
        self.brand_account = brand_account
        self.outlet = outlet

    # -- Parsing ---------------------------------------------------------

    def parse(self, content, fmt):
        """Parse raw file content into a list of row dicts.

        ``fmt`` is ``"csv"`` or ``"json"``. Raises ``ValueError`` on a malformed
        file (this is a batch-level failure, not a per-row error).
        """
        fmt = (fmt or "").lower()
        if isinstance(content, bytes):
            content = content.decode("utf-8")
        if fmt == "csv":
            return list(csv.DictReader(io.StringIO(content)))
        if fmt == "json":
            data = json.loads(content)
            if isinstance(data, dict):
                data = data.get("products", data.get("rows", []))
            if not isinstance(data, list):
                raise ValueError("JSON import must be a list of row objects.")
            return data
        raise ValueError(f"Unsupported import format: {fmt!r}")

    # -- Import ----------------------------------------------------------

    def import_rows(self, rows):
        """Validate and upsert each row, isolating per-row failures."""
        result = ImportResult()
        for index, row in enumerate(rows):
            row_id = self._row_identifier(row, index)
            try:
                validated = self._validate_row(row)
            except ValueError as exc:
                result.add_error(row_id, exc)
                continue
            try:
                with transaction.atomic():
                    _, created = self._upsert(validated)
            except Exception as exc:  # noqa: BLE001 - isolate row, keep batch going
                logger.warning("Catalog import row %s failed: %s", row_id, exc)
                result.add_error(row_id, exc)
                continue
            if created:
                result.created += 1
            else:
                result.updated += 1
        return result

    def import_content(self, content, fmt):
        """Convenience: parse then import raw file content."""
        rows = self.parse(content, fmt)
        return self.import_rows(rows)

    # -- Helpers ---------------------------------------------------------

    def _row_identifier(self, row, index):
        """Prefer external_key for the error identifier, else the row index."""
        if isinstance(row, dict):
            key = row.get("external_key")
            if key:
                return str(key)
        return f"row {index}"

    def _validate_row(self, row):
        """Validate a single row and return a normalized dict.

        Raises ``ValueError`` with a human-readable reason on invalid input.
        """
        if not isinstance(row, dict):
            raise ValueError("Row must be an object/mapping.")

        external_key = (row.get("external_key") or "").strip()
        if not external_key:
            raise ValueError("Missing required field: external_key")

        name = (row.get("name") or "").strip()
        if not name:
            raise ValueError("Missing required field: name")

        cleaned = {
            "external_key": external_key,
            "name": name,
            "description": (row.get("description") or "").strip(),
            "in_stock": self._coerce_bool(row.get("in_stock")),
            "attributes": self._coerce_attributes(row.get("attributes")),
            "category": self._resolve_category(row.get("category")),
        }
        return cleaned

    def _coerce_bool(self, value):
        if value is None:
            return True
        if isinstance(value, bool):
            return value
        normalized = str(value).strip().lower()
        if normalized == "":
            return True
        if normalized in _TRUE_VALUES:
            return True
        if normalized in _FALSE_VALUES:
            return False
        raise ValueError(f"Invalid boolean for in_stock: {value!r}")

    def _coerce_attributes(self, value):
        if value in (None, ""):
            return {}
        if isinstance(value, dict):
            return value
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            raise ValueError(f"attributes must be a JSON object, got {value!r}")
        if not isinstance(parsed, dict):
            raise ValueError("attributes must be a JSON object.")
        return parsed

    def _resolve_category(self, value):
        """Resolve a category reference (name) within the brand, or None."""
        if value in (None, ""):
            return None
        category = Category.objects.filter(
            brand_account=self.brand_account, name=str(value).strip()
        ).first()
        if category is None:
            raise ValueError(f"Unknown category: {value!r}")
        return category

    def _upsert(self, validated):
        """Create or update the Product on the dedup tuple.

        Returns ``(product, created)``.
        """
        external_key = validated.pop("external_key")
        return Product.objects.update_or_create(
            brand_account=self.brand_account,
            outlet=self.outlet,
            external_key=external_key,
            defaults=validated,
        )
