from rest_framework import serializers

from apps.ai_service.models import IngestionRun


class IngestionRunSerializer(serializers.ModelSerializer):
    """Serializer for catalog ingestion run status/counts.

    ``brand_account`` is resolved from ``request.brand_account`` (set by the
    RBAC middleware) and is never accepted from the client, so callers cannot
    create or observe runs under another brand. ``run_type`` is writable so a
    trigger can request a ``full`` (default) or ``delta`` run; all other fields
    are read-only status/count outputs owned by the pipeline.
    """

    brand_account = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = IngestionRun
        fields = [
            "id",
            "brand_account",
            "status",
            "run_type",
            "trigger_source",
            "extracted_count",
            "embedded_count",
            "upserted_count",
            "removed_count",
            "error_count",
            "error_detail",
            "started_at",
            "finished_at",
            "task_id",
            "staging_uri",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "brand_account",
            "status",
            "trigger_source",
            "extracted_count",
            "embedded_count",
            "upserted_count",
            "removed_count",
            "error_count",
            "error_detail",
            "started_at",
            "finished_at",
            "task_id",
            "staging_uri",
            "created_at",
            "updated_at",
        ]


class IndexPushRequestSerializer(serializers.Serializer):
    """Validates the POST body for the index-push endpoint.

    Only ``run_id`` (the staged :class:`IngestionRun` to push) is accepted from
    the client; every other push input — brand scope, staging artifact location,
    availability gating — is resolved server-side. ``run_id`` must be a valid
    UUID; malformed or missing values are rejected by the field.
    """

    run_id = serializers.UUIDField()


class BatchEmbedItemSerializer(serializers.Serializer):
    """Validates a single item in the POST body for POST /api/v1/ai/ingestion/batch/.

    Each item carries the vector datapoint ``id``, the ``text`` to embed, and
    optional ``metadata`` (e.g. brand_uuid, outlet_uuid, category_top,
    category_path, in_stock).
    """

    id = serializers.CharField(max_length=512)
    text = serializers.CharField()
    metadata = serializers.DictField(required=False, default=dict)


class BatchEmbedRequestSerializer(serializers.Serializer):
    """Validates the POST body for POST /api/v1/ai/ingestion/batch/.

    Requires a non-empty ``items`` list, capped at 5000 entries as a guardrail
    for the sync request that stages the batch to GCS.
    """

    items = BatchEmbedItemSerializer(many=True, allow_empty=False)

    def validate_items(self, value):
        if len(value) > 5000:
            raise serializers.ValidationError("A batch may contain at most 5000 items.")
        return value


class StrictCharField(serializers.CharField):
    """CharField that rejects non-string input instead of coercing it.

    DRF's ``CharField`` coerces bare scalars (``123``, ``1.5``, ``True``) to
    strings in ``to_internal_value`` before any ``validate_*`` hook runs, so it
    would silently accept a non-string ``query``. This subclass raises a 400
    (naming the field) when the input is not a ``str``, then defers to the base
    field for trim + length validation.
    """

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)

    default_error_messages = {"invalid": "Not a valid string."}


class RecommenderQueryRequestSerializer(serializers.Serializer):
    """Validates the POST body for POST /api/v1/ai/recommendations/query/.

    ``trim_whitespace`` + ``min_length=1`` rejects empty / whitespace-only
    queries with a 400 naming the ``query`` field; ``max_length=1000`` rejects
    oversized queries (applied to the trimmed value). ``threshold`` is an
    optional float bounded to the inclusive range [0.0, 1.0]; DRF rejects
    non-numeric and out-of-range values with a 400 naming the ``threshold``
    field. A missing ``threshold`` is simply absent from ``validated_data``,
    letting the view fall back to the ``RAG_MATCH_THRESHOLD`` setting.
    """

    query = StrictCharField(trim_whitespace=True, min_length=1, max_length=1000)
    threshold = serializers.FloatField(required=False, min_value=0.0, max_value=1.0)
