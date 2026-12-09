"""Custom DRF exception handler implementing the envelope error format."""

import logging

from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)


def envelope_exception_handler(exc, context):
    """Format all exceptions into the envelope {data, meta, errors} structure."""
    # Call DRF's default handler first to get standard error response
    response = drf_exception_handler(exc, context)

    request = context.get("request")
    request_id = getattr(request, "correlation_id", None) if request else None

    if response is None:
        # Unhandled exception — return generic 500
        logger.exception("Unhandled exception: %s", exc)
        error_data = {
            "data": None,
            "meta": {
                "request_id": request_id,
                "timestamp": timezone.now().isoformat(),
            },
            "errors": [
                {
                    "code": "server_error",
                    "message": "An unexpected error occurred.",
                    "field": None,
                }
            ],
        }
        return Response(error_data, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    # Parse DRF's error detail into envelope format
    errors = _parse_errors(response)

    envelope = {
        "data": None,
        "meta": {
            "request_id": request_id,
            "timestamp": timezone.now().isoformat(),
        },
        "errors": errors,
    }

    response.data = envelope
    return response


def _parse_errors(response):
    """Convert DRF error response data into a list of error entries."""
    errors = []
    detail = response.data
    status_code = response.status_code

    if isinstance(detail, list):
        # Non-field errors as list
        for item in detail:
            errors.append({
                "code": _get_error_code(item, status_code),
                "message": str(item),
                "field": None,
            })
    elif isinstance(detail, dict):
        for field, messages in detail.items():
            if field in ("detail", "non_field_errors"):
                # Non-field errors
                if isinstance(messages, list):
                    for msg in messages:
                        errors.append({
                            "code": _get_error_code(msg, status_code),
                            "message": str(msg),
                            "field": None,
                        })
                else:
                    errors.append({
                        "code": _get_error_code(messages, status_code),
                        "message": str(messages),
                        "field": None,
                    })
            else:
                # Field-level errors
                if isinstance(messages, list):
                    for msg in messages:
                        errors.append({
                            "code": _get_error_code(msg, status_code),
                            "message": str(msg),
                            "field": field,
                        })
                else:
                    errors.append({
                        "code": _get_error_code(messages, status_code),
                        "message": str(messages),
                        "field": field,
                    })
    else:
        # Simple string detail
        errors.append({
            "code": _get_error_code(detail, status_code),
            "message": str(detail),
            "field": None,
        })

    return errors or [{"code": "error", "message": "An error occurred.", "field": None}]


def _get_error_code(detail, status_code):
    """Extract error code from ErrorDetail or derive from status code."""
    if hasattr(detail, "code") and detail.code:
        return str(detail.code)
    code_map = {
        400: "validation_error",
        401: "authentication_failed",
        403: "permission_denied",
        404: "not_found",
        405: "method_not_allowed",
        429: "throttled",
    }
    return code_map.get(status_code, "error")
