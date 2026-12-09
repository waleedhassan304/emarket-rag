"""Reusable schema decorators for drf-spectacular."""

from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema


def brand_scoped_endpoint(summary, **kwargs):
    """Decorator for endpoints requiring brand context (X-Brand-ID header)."""
    responses = kwargs.pop("responses", {})
    responses.setdefault(
        403, OpenApiResponse(description="Insufficient permissions or wrong brand context")
    )
    return extend_schema(
        summary=summary,
        parameters=[
            OpenApiParameter(
                name="X-Brand-ID",
                type=str,
                location=OpenApiParameter.HEADER,
                required=True,
                description="Brand account UUID for multi-tenant scoping",
            ),
        ],
        responses=responses,
        **kwargs,
    )


def api_auth_required(summary, **kwargs):
    """Decorator for endpoints requiring JWT authentication."""
    responses = kwargs.pop("responses", {})
    responses.setdefault(
        401,
        OpenApiResponse(
            description="Authentication credentials were not provided or are invalid"
        ),
    )
    return extend_schema(
        summary=summary,
        auth=[{"BearerAuth": []}],
        responses=responses,
        **kwargs,
    )


def api_paginated(summary, **kwargs):
    """Decorator documenting cursor-based pagination parameters."""
    parameters = kwargs.pop("parameters", [])
    parameters.extend(
        [
            OpenApiParameter(
                name="cursor",
                type=str,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Pagination cursor for the next page of results",
            ),
            OpenApiParameter(
                name="page_size",
                type=int,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Number of results per page (max 100, default 25)",
            ),
        ]
    )
    return extend_schema(
        summary=summary,
        parameters=parameters,
        **kwargs,
    )
