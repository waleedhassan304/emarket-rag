from django.db import models

from apps.core.models import BaseModel


class Category(BaseModel):
    """Per-brand self-referencing category tree of arbitrary depth."""

    brand_account = models.ForeignKey(
        "identity.BrandAccount",
        on_delete=models.CASCADE,
        related_name="categories",
    )
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
    )
    name = models.CharField(max_length=255)
    slug = models.SlugField(blank=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_category"
        constraints = [
            models.UniqueConstraint(
                fields=["brand_account", "parent", "name"],
                name="uq_catalog_category_brand_parent_name",
            ),
        ]

    def __str__(self):
        return self.name

    def _ancestors_root_first(self):
        """Return ancestor Category chain from root down to self (inclusive)."""
        chain = []
        node = self
        while node is not None:
            chain.append(node)
            node = node.parent
        chain.reverse()
        return chain

    def category_path(self):
        """Readable ancestor-to-leaf path joined by ' > ' (root first)."""
        return " > ".join(node.name for node in self._ancestors_root_first())

    def top_category(self):
        """Return the top-level ancestor's name."""
        return self._ancestors_root_first()[0].name


class Product(BaseModel):
    """Catalog product scoped to a brand account and outlet."""

    brand_account = models.ForeignKey(
        "identity.BrandAccount",
        on_delete=models.CASCADE,
        related_name="products",
    )
    outlet = models.ForeignKey(
        "identity.Outlet",
        on_delete=models.CASCADE,
        related_name="products",
    )
    category = models.ForeignKey(
        Category,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="products",
    )
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    external_key = models.CharField(max_length=255)
    in_stock = models.BooleanField(default=True)
    attributes = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "catalog_product"
        constraints = [
            models.UniqueConstraint(
                fields=["brand_account", "outlet", "external_key"],
                name="uq_catalog_product_brand_outlet_external_key",
            ),
        ]
        indexes = [
            models.Index(fields=["brand_account", "outlet"]),
            models.Index(fields=["updated_at"]),
        ]

    def __str__(self):
        return self.name
