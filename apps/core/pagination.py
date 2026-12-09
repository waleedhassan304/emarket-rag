"""Custom pagination implementing the envelope convention."""

from collections import OrderedDict

from rest_framework.pagination import CursorPagination
from rest_framework.response import Response


class EnvelopePagination(CursorPagination):
    """Cursor-based pagination that places metadata in the envelope meta field."""

    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100
    ordering = "-created_at"

    def get_paginated_response(self, data):
        """Return paginated response in envelope format."""
        return Response(
            OrderedDict(
                [
                    ("data", data),
                    (
                        "meta",
                        OrderedDict(
                            [
                                ("cursor", self.get_next_link()),
                                ("count", None),
                                ("next", self.get_next_link()),
                                ("previous", self.get_previous_link()),
                            ]
                        ),
                    ),
                    ("errors", None),
                ]
            )
        )

    def get_paginated_response_schema(self, schema):
        """Return schema for paginated envelope response."""
        return {
            "type": "object",
            "required": ["data", "meta", "errors"],
            "properties": {
                "data": schema,
                "meta": {
                    "type": "object",
                    "properties": {
                        "cursor": {"type": "string", "nullable": True},
                        "count": {"type": "integer", "nullable": True},
                        "next": {"type": "string", "nullable": True, "format": "uri"},
                        "previous": {"type": "string", "nullable": True, "format": "uri"},
                    },
                },
                "errors": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "code": {"type": "string"},
                            "message": {"type": "string"},
                            "field": {"type": "string", "nullable": True},
                        },
                        "required": ["code", "message"],
                    },
                    "nullable": True,
                },
            },
        }
