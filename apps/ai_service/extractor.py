"""Catalog extraction for the batch ingestion pipeline.

``CatalogExtractor`` reads active, in-stock, non-soft-deleted ``Product``
records scoped to a brand (and optionally an outlet), resolves each product's
category path, flattens its free-form ``attributes`` into both the embedding
text and the record metadata, and yields ``(id, text, metadata)`` tuples.

The vector ``id`` is derived deterministically from the
``(brand_account, outlet, external_key)`` tuple so re-indexing the same product
with unchanged content produces an identical id (idempotent upsert).

This module reads catalog data only; it does not construct any Vertex/GCS
connections and it never surfaces consumer PII.
"""

from apps.catalog.models import Product


class CatalogExtractor:
    """Turn scoped catalog products into embeddable text + metadata records."""

    def __init__(self, brand_account, outlet=None):
        """Scope extraction to a brand account and, optionally, one outlet.

        ``brand_account`` and ``outlet`` may be model instances or their UUID
        primary keys (Django resolves both forms in ``filter``).
        """
        self.brand_account = brand_account
        self.outlet = outlet

    def get_queryset(self):
        """Return the scoped, in-stock, non-soft-deleted product queryset.

        Soft-deleted rows are already excluded by the ``objects`` manager.
        """
        qs = Product.objects.filter(
            brand_account=self.brand_account,
            in_stock=True,
        ).select_related("category", "outlet", "brand_account")
        if self.outlet is not None:
            qs = qs.filter(outlet=self.outlet)
        return qs

    @staticmethod
    def _flatten_attributes(attributes):
        """Flatten the ``attributes`` JSON dict into ``"key: value"`` strings."""
        if not attributes:
            return []
        return [f"{key}: {value}" for key, value in attributes.items()]

    @staticmethod
    def build_id(brand_uuid, outlet_uuid, external_key):
        """Derive the deterministic vector id for a product."""
        return f"{brand_uuid}:{outlet_uuid}:{external_key}"

    def build_text(self, product, category_path, flattened_attributes):
        """Build the embedding text: name, description, path, then attributes."""
        lines = [
            product.name,
            product.description,
            category_path,
        ]
        lines.extend(flattened_attributes)
        return "\n".join(lines)

    @staticmethod
    def _safe_str(value):
        """Return a string, substituting ``""`` for null/blank values."""
        return value if value else ""

    @staticmethod
    def _category_chain(category):
        """Return the subcategory chain (root-first names below the top)."""
        if category is None:
            return []
        ancestors = category._ancestors_root_first()
        # Drop the top-level category; the remainder is the subcategory chain.
        return [node.name for node in ancestors[1:]]

    def _build_record(self, product):
        """Build the ``(id, text, metadata)`` record for a single product.

        ``text`` is the ``page_content`` persisted in the staged artifact, and
        ``metadata`` carries the full catalog contract (brand/outlet/category/
        product fields plus flattened ``attr_*``). Optional source fields that
        are null/blank are substituted with safe empty values so no required key
        is ever omitted and building never raises. Only brand/outlet/category/
        product catalog data is emitted — never consumer PII.
        """
        category = product.category
        category_path = category.category_path() if category else ""
        flattened = self._flatten_attributes(product.attributes)

        brand_uuid = str(product.brand_account_id)
        outlet_uuid = str(product.outlet_id)

        vector_id = self.build_id(brand_uuid, outlet_uuid, product.external_key)
        text = self.build_text(product, category_path, flattened)

        brand = product.brand_account
        outlet = product.outlet

        metadata = {
            # Brand fields.
            "brand_uuid": brand_uuid,
            "brand_name": self._safe_str(brand.name if brand else ""),
            "brand_slug": self._safe_str(brand.slug if brand else ""),
            # Outlet fields.
            "outlet_uuid": outlet_uuid,
            "outlet_name": self._safe_str(outlet.name if outlet else ""),
            "outlet_phone": self._safe_str(outlet.phone if outlet else ""),
            "outlet_address": self._safe_str(outlet.address if outlet else ""),
            "outlet_operating_hours": (
                outlet.operating_hours if outlet and outlet.operating_hours else {}
            ),
            "outlet_tax_id": self._safe_str(outlet.tax_id if outlet else ""),
            "outlet_registration_id": self._safe_str(
                outlet.registration_id if outlet else ""
            ),
            # Category fields.
            "category_top": category.top_category() if category else "",
            "category_path": category_path,
            "category_name": self._safe_str(category.name if category else ""),
            "category_chain": self._category_chain(category),
            # Product fields.
            "external_key": product.external_key,
            "name": product.name,
            "description": self._safe_str(product.description),
            "in_stock": product.in_stock,
            "updated_at": (
                product.updated_at.isoformat() if product.updated_at else ""
            ),
        }
        # Flatten free-form attributes into metadata (namespaced to avoid
        # clobbering the reserved keys above).
        for key, value in (product.attributes or {}).items():
            metadata[f"attr_{key}"] = value

        return vector_id, text, metadata

    def extract(self):
        """Yield ``(id, text, metadata)`` for each in-scope product."""
        for product in self.get_queryset().iterator():
            yield self._build_record(product)
