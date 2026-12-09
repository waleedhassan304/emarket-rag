"""Custom DRF renderer implementing the response envelope convention."""

from django.utils import timezone
from rest_framework.renderers import JSONRenderer


class EnvelopeRenderer(JSONRenderer):
    """Wrap all API responses in {data, meta, errors} envelope."""

    def render(self, data, accepted_media_type=None, renderer_context=None):
        """Render response data inside the envelope structure."""
        response = renderer_context.get("response") if renderer_context else None
        request = renderer_context.get("request") if renderer_context else None

        # Get correlation ID from request (set by CorrelationIdMiddleware)
        request_id = getattr(request, "correlation_id", None) if request else None

        # If data is already enveloped (e.g., from exception handler), pass through
        if isinstance(data, dict) and set(data.keys()) == {"data", "meta", "errors"}:
            return super().render(data, accepted_media_type, renderer_context)

        # Build envelope
        envelope = {
            "data": data,
            "meta": {
                "request_id": request_id,
                "timestamp": timezone.now().isoformat(),
            },
            "errors": None,
        }

        return super().render(envelope, accepted_media_type, renderer_context)
