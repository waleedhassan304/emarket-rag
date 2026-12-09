"""Core view mixins for Pulse API (WBS-08).

Provides VersionedSerializerMixin and DynamicFieldsMixin for
API versioning and payload optimization.
"""
from django.core.exceptions import ImproperlyConfigured


class VersionedSerializerMixin:
    """Select serializer class based on request.version.

    Views using this mixin must define a `versioned_serializers` dict
    mapping version strings to serializer classes. Falls back to the
    view's `serializer_class` if version is not in the dict.

    Example:
        class MyView(VersionedSerializerMixin, APIView):
            serializer_class = MySerializerV1
            versioned_serializers = {
                "v1": MySerializerV1,
                "v2": MySerializerV2,
            }
    """

    versioned_serializers: dict = None

    def get_serializer_class(self):
        if not hasattr(self, "versioned_serializers") or self.versioned_serializers is None:
            raise ImproperlyConfigured(
                f"{self.__class__.__name__} must define 'versioned_serializers' dict "
                f"when using VersionedSerializerMixin."
            )
        version = getattr(self.request, "version", None)
        return self.versioned_serializers.get(version, self.serializer_class)


class DynamicFieldsMixin:
    """Allow clients to specify ?fields=id,name to reduce payload size.

    Inspects the `fields` query parameter and removes any serializer
    fields not in the requested set. If the param is absent or empty,
    all fields are returned.

    Example:
        GET /api/v1/products/?fields=id,name,price
        → response includes only id, name, price fields
    """

    def get_serializer(self, *args, **kwargs):
        serializer = super().get_serializer(*args, **kwargs)
        fields_param = self.request.query_params.get("fields", "")

        # Return all fields when param absent or empty/whitespace-only
        if not fields_param or not fields_param.strip():
            return serializer

        # Parse requested field names
        requested = {f.strip() for f in fields_param.split(",") if f.strip()}
        existing = set(serializer.fields.keys())

        # Keep only intersection of requested and existing fields
        allowed = existing & requested
        for field_name in existing - allowed:
            serializer.fields.pop(field_name)

        return serializer
