from rest_framework import serializers

from apps.catalog.models import Category, Product


class CategorySerializer(serializers.ModelSerializer):
    """Serializer for the per-brand Category tree.

    ``brand_account`` is never accepted from the client; it is resolved from
    ``request.brand_account`` (set by the RBAC middleware) on write so callers
    cannot create categories under another brand. ``parent`` is validated to
    belong to the same brand.
    """

    brand_account = serializers.PrimaryKeyRelatedField(read_only=True)
    category_path = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = [
            "id",
            "brand_account",
            "parent",
            "name",
            "slug",
            "order",
            "category_path",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "brand_account", "created_at", "updated_at"]

    def get_category_path(self, obj):
        return obj.category_path()

    def _brand_account(self):
        request = self.context.get("request")
        return getattr(request, "brand_account", None) if request else None

    def validate_parent(self, value):
        """Ensure the parent category belongs to the requester's brand."""
        if value is None:
            return value
        brand_account = self._brand_account()
        if brand_account is not None and value.brand_account_id != brand_account.id:
            raise serializers.ValidationError(
                "Parent category must belong to the same brand account."
            )
        return value

    def create(self, validated_data):
        brand_account = self._brand_account()
        if brand_account is None:
            raise serializers.ValidationError(
                "A brand account context is required to create a category."
            )
        validated_data["brand_account"] = brand_account
        return super().create(validated_data)


class ProductSerializer(serializers.ModelSerializer):
    """Serializer for catalog products.

    ``brand_account`` is resolved from ``request.brand_account`` on write and is
    never accepted from the client. ``outlet`` and ``category`` are validated to
    belong to the same brand so products cannot be scoped across tenants.
    """

    brand_account = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = Product
        fields = [
            "id",
            "brand_account",
            "outlet",
            "category",
            "name",
            "description",
            "external_key",
            "in_stock",
            "attributes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "brand_account", "created_at", "updated_at"]

    def _brand_account(self):
        request = self.context.get("request")
        return getattr(request, "brand_account", None) if request else None

    def validate_outlet(self, value):
        """Ensure the outlet belongs to the requester's brand."""
        brand_account = self._brand_account()
        if brand_account is not None and value.brand_account_id != brand_account.id:
            raise serializers.ValidationError(
                "Outlet must belong to the same brand account."
            )
        return value

    def validate_category(self, value):
        """Ensure the category belongs to the requester's brand."""
        if value is None:
            return value
        brand_account = self._brand_account()
        if brand_account is not None and value.brand_account_id != brand_account.id:
            raise serializers.ValidationError(
                "Category must belong to the same brand account."
            )
        return value

    def create(self, validated_data):
        brand_account = self._brand_account()
        if brand_account is None:
            raise serializers.ValidationError(
                "A brand account context is required to create a product."
            )
        validated_data["brand_account"] = brand_account
        return super().create(validated_data)
