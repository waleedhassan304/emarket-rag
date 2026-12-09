import uuid

from celery import current_app
from rest_framework import status, viewsets
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.ai_service import connection
from apps.catalog.models import Category, Product
from apps.identity.models import Outlet
from apps.catalog.serializers import CategorySerializer, ProductSerializer

_IMPORT_TASK_NAME = "ai_service.tasks.import_catalog_file"
_ALLOWED_IMPORT_FORMATS = {"csv", "json"}
_MAX_IMPORT_FILE_BYTES = 25 * 1024 * 1024  # 25 MB


class CategoryViewSet(viewsets.ModelViewSet):
    """CRUD for the per-brand Category tree.

    Querysets are scoped to ``request.brand_account`` (set by the RBAC
    middleware) so callers never see or mutate another brand's categories.
    ``destroy()`` soft-deletes; deleting a category that still has children or
    products is rejected with 409 to honour the ``PROTECT`` foreign keys.
    """

    serializer_class = CategorySerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        brand_account = getattr(self.request, "brand_account", None)
        return Category.objects.filter(brand_account=brand_account)

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        if instance.children.exists() or instance.products.exists():
            return Response(
                {
                    "detail": (
                        "Cannot delete a category that still has child categories "
                        "or products. Reassign or remove dependents first."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )
        instance.soft_delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProductViewSet(viewsets.ModelViewSet):
    """CRUD for catalog products.

    Querysets are scoped to ``request.brand_account`` and are filterable by
    ``outlet``, ``category``, and ``in_stock`` query params on the list action.
    ``destroy()`` performs a soft-delete and returns 204.
    """

    serializer_class = ProductSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        brand_account = getattr(self.request, "brand_account", None)
        queryset = Product.objects.filter(brand_account=brand_account)

        outlet = self.request.query_params.get("outlet")
        if outlet is not None:
            queryset = queryset.filter(outlet=outlet)

        category = self.request.query_params.get("category")
        if category is not None:
            queryset = queryset.filter(category=category)

        in_stock = self.request.query_params.get("in_stock")
        if in_stock is not None:
            queryset = queryset.filter(
                in_stock=in_stock.lower() in ("1", "true", "yes")
            )

        return queryset

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        instance.soft_delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class CatalogImportAPIView(APIView):
    """Async CSV/JSON catalog bulk import.

    Accepts a multipart upload of a CSV or JSON file, validates the file and
    its declared format, resolves the target outlet within the requester's
    brand, stages the raw file to GCS, and enqueues ``import_catalog_file`` on
    the ``ai_processing`` queue. Returns 202 with the async job id; per-row
    results are reported by the import task, not synchronously here.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, *args, **kwargs):
        brand_account = getattr(request, "brand_account", None)
        if brand_account is None:
            return Response(
                {"detail": "A brand account context is required to import."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        upload = request.FILES.get("file")
        if upload is None:
            return Response(
                {"detail": "No file provided. Upload a CSV or JSON file as 'file'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        fmt = self._resolve_format(request, upload)
        if fmt not in _ALLOWED_IMPORT_FORMATS:
            return Response(
                {"detail": "Unsupported format. Provide a CSV or JSON file."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if upload.size and upload.size > _MAX_IMPORT_FILE_BYTES:
            return Response(
                {"detail": "Import file exceeds the maximum allowed size."},
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        outlet = self._resolve_outlet(request, brand_account)
        if outlet is None:
            return Response(
                {"detail": "A valid outlet belonging to your brand is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        file_ref = self._stage_file(brand_account, upload, fmt)

        job_id = str(uuid.uuid4())
        current_app.send_task(
            _IMPORT_TASK_NAME,
            kwargs={
                "brand_account_id": str(brand_account.id),
                "outlet_id": str(outlet.id),
                "file_ref": file_ref,
                "fmt": fmt,
            },
            queue="ai_processing",
            task_id=job_id,
        )

        return Response(
            {"job_id": job_id, "status": "pending", "file_ref": file_ref},
            status=status.HTTP_202_ACCEPTED,
        )

    def _resolve_format(self, request, upload):
        """Prefer an explicit ``format`` field, else infer from the filename."""
        fmt = (request.data.get("format") or "").strip().lower()
        if fmt:
            return fmt
        name = (upload.name or "").lower()
        if name.endswith(".csv"):
            return "csv"
        if name.endswith(".json"):
            return "json"
        return ""

    def _resolve_outlet(self, request, brand_account):
        """Resolve the target outlet, scoped to the requester's brand."""
        outlet_id = request.data.get("outlet") or request.data.get("outlet_id")
        if not outlet_id:
            return None
        return (
            Outlet.objects.filter(brand_account=brand_account, id=outlet_id).first()
        )

    def _stage_file(self, brand_account, upload, fmt):
        """Upload the raw import file to GCS and return its blob path.

        The blob path is passed to the async task as ``file_ref`` (JSON
        serializable); the task reads the file content back from GCS.
        """
        blob_path = f"catalog-import/{brand_account.id}/{uuid.uuid4()}.{fmt}"
        bucket = connection.get_bucket()
        blob = bucket.blob(blob_path)
        upload.seek(0)
        blob.upload_from_file(upload, content_type=upload.content_type)
        return blob_path
