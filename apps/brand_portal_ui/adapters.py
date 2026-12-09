"""Adapters mapping portal form rows to the ai_service batch item contract.

The portal collects products through a form/formset and must hand the existing
batch ingestion pipeline the exact ``{id, text, metadata}`` shape it already
consumes. This module performs that transform and validates the result with
``BatchEmbedRequestSerializer`` (required ``id``/``text`` fields and the
5000-item cap) before the calling view stages and enqueues the batch.

``brand_account`` is always resolved server-side by the view and passed in; it
is never taken from the form.
"""
from apps.ai_service.serializers import BatchEmbedRequestSerializer


def _parse_attributes(attributes):
    """Return attribute key/value pairs as a dict.

    Accepts either an already-parsed dict (used as-is) or free-form text with
    one ``key: value`` pair per line. Blank lines and lines without a ``:``
    separator are skipped. Keys and values are stripped of surrounding
    whitespace.
    """
    if isinstance(attributes, dict):
        return attributes

    if not attributes:
        return {}

    parsed = {}
    for line in str(attributes).splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        if key:
            parsed[key] = value.strip()
    return parsed


def _category_top(category_path):
    """First segment of ``category_path``.

    The catalog convention joins categories with `` > `` (see
    ``Category.category_path``); some callers may use ``/``. Split on both so
    the top-level category is extracted regardless of separator.
    """
    top = (category_path or "").split(">", 1)[0]
    top = top.split("/", 1)[0]
    return top.strip()


def product_rows_to_batch_items(brand_account, rows):
    """Map cleaned product rows to validated batch items.

    ``rows`` is an iterable of dicts (cleaned formset data) with keys ``name``,
    ``description``, ``category_path``, ``external_key``, ``in_stock`` and
    ``attributes`` (free-form ``key: value`` text or a dict).

    Each item is ``{id, text, metadata}`` where:
    - ``id`` = ``f"{brand_account.id}:{external_key}"``
    - ``text`` = newline-joined name, description, category_path, then one
      ``key: value`` line per attribute
    - ``metadata`` = ``{brand_uuid, category_top, category_path, in_stock,
      external_key}``

    Validates the resulting list via ``BatchEmbedRequestSerializer`` and
    returns the validated list of item dicts. Raises the serializer's
    ``ValidationError`` if the batch is invalid.
    """
    brand_uuid = str(brand_account.id)
    items = []

    for row in rows:
        external_key = row.get("external_key")
        category_path = row.get("category_path") or ""
        attributes = _parse_attributes(row.get("attributes"))
        in_stock = bool(row.get("in_stock"))

        text_lines = [
            row.get("name") or "",
            row.get("description") or "",
            category_path,
        ]
        text_lines.extend(f"{key}: {value}" for key, value in attributes.items())

        items.append(
            {
                "id": f"{brand_account.id}:{external_key}",
                "text": "\n".join(text_lines),
                "metadata": {
                    "brand_uuid": brand_uuid,
                    "category_top": _category_top(category_path),
                    "category_path": category_path,
                    "in_stock": in_stock,
                    "external_key": external_key,
                },
            }
        )

    serializer = BatchEmbedRequestSerializer(data={"items": items})
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data["items"]
