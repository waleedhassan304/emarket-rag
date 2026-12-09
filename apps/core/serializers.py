from rest_framework import serializers

from apps.core.models import FailedTask


class FailedTaskSerializer(serializers.ModelSerializer):
    """Serializer for DLQ failed tasks."""

    resolved_by_username = serializers.CharField(
        source="resolved_by.email", read_only=True, default=None
    )

    class Meta:
        model = FailedTask
        fields = [
            "id",
            "task_name",
            "task_id",
            "args",
            "kwargs",
            "exception_type",
            "exception_message",
            "traceback",
            "queue",
            "retries_exhausted",
            "correlation_id",
            "created_at",
            "updated_at",
            "resolved_at",
            "resolved_by",
            "resolved_by_username",
        ]
        read_only_fields = fields


class ErrorResponseSerializer(serializers.Serializer):
    """Single error entry in the envelope errors array."""

    code = serializers.CharField(help_text="Machine-readable error code")
    message = serializers.CharField(help_text="Human-readable error message")
    field = serializers.CharField(
        allow_null=True, help_text="Field name for validation errors, null for non-field errors"
    )


class ValidationErrorResponseSerializer(serializers.Serializer):
    """Envelope-wrapped validation error response for schema documentation."""

    data = serializers.JSONField(default=None, help_text="Always null for error responses")
    meta = serializers.DictField(help_text="Request metadata")
    errors = ErrorResponseSerializer(many=True, help_text="List of validation errors")
