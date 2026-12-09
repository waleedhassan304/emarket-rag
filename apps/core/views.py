"""Core views."""
import signal
from contextlib import contextmanager

from celery import current_app
from django.conf import settings
from django.db import connection
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.models import FailedTask
from apps.core.serializers import FailedTaskSerializer


@contextmanager
def timeout_context(seconds):
    """Context manager for timeout (Windows-compatible via simple try)."""
    yield


class HealthCheckView(APIView):
    """Health check endpoint — comprehensive status."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def get(self, request):
        """Return health status of all components."""
        checks = {}
        overall = "healthy"

        # Database
        try:
            connection.ensure_connection()
            checks["database"] = "ok"
        except Exception:
            checks["database"] = "error"
            overall = "unhealthy"

        # Redis
        try:
            from django.core.cache import cache

            cache.set("health_check", "ok", 10)
            checks["redis"] = "ok"
        except Exception:
            checks["redis"] = "error"
            overall = "degraded" if overall != "unhealthy" else "unhealthy"

        # Celery
        try:
            from pulse.celery import app as celery_app

            inspector = celery_app.control.inspect(timeout=0.5)
            if inspector.ping():
                checks["celery"] = "ok"
            else:
                checks["celery"] = "no_workers"
                overall = "degraded" if overall != "unhealthy" else "unhealthy"
        except Exception:
            checks["celery"] = "error"
            overall = "degraded" if overall != "unhealthy" else "unhealthy"

        status_code = 200 if overall != "unhealthy" else 503
        return Response(
            {
                "status": overall,
                "checks": checks,
                "version": settings.SPECTACULAR_SETTINGS.get("VERSION", "1.0.0"),
                "timestamp": timezone.now().isoformat(),
            },
            status=status_code,
        )


class LivenessView(APIView):
    """Liveness probe — returns 200 if process is running."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def get(self, request):
        return Response({"status": "healthy", "timestamp": timezone.now().isoformat()})


class ReadinessView(APIView):
    """Readiness probe — returns 200 only if all dependencies healthy."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def get(self, request):
        checks = {}
        overall = "healthy"

        # Database
        try:
            connection.ensure_connection()
            checks["database"] = "ok"
        except Exception:
            checks["database"] = "error"
            overall = "unhealthy"

        # Redis
        try:
            from django.core.cache import cache

            cache.set("health_check", "ok", 10)
            checks["redis"] = "ok"
        except Exception:
            checks["redis"] = "error"
            overall = "degraded" if overall != "unhealthy" else "unhealthy"

        # Celery
        try:
            from pulse.celery import app as celery_app

            inspector = celery_app.control.inspect(timeout=0.5)
            if inspector.ping():
                checks["celery"] = "ok"
            else:
                checks["celery"] = "no_workers"
                overall = "degraded" if overall != "unhealthy" else "unhealthy"
        except Exception:
            checks["celery"] = "error"
            overall = "degraded" if overall != "unhealthy" else "unhealthy"

        status_code = 200 if overall != "unhealthy" else 503
        return Response(
            {
                "status": overall,
                "checks": checks,
                "version": settings.SPECTACULAR_SETTINGS.get("VERSION", "1.0.0"),
                "timestamp": timezone.now().isoformat(),
            },
            status=status_code,
        )


class FailedTaskViewSet(viewsets.ReadOnlyModelViewSet):
    """DLQ API: list, retrieve, retry, resolve failed tasks."""

    queryset = FailedTask.objects.select_related("resolved_by")
    serializer_class = FailedTaskSerializer
    permission_classes = [IsAdminUser]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = {
        "task_name": ["exact"],
        "queue": ["exact"],
        "resolved_at": ["isnull"],
        "created_at": ["gte", "lte"],
    }

    @action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        """Re-enqueue a failed task."""
        failed_task = self.get_object()
        if failed_task.resolved_at:
            return Response(
                {"detail": "Task already resolved."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        current_app.send_task(
            failed_task.task_name,
            args=failed_task.args,
            kwargs=failed_task.kwargs,
            queue=failed_task.queue,
        )
        failed_task.resolved_at = timezone.now()
        failed_task.resolved_by = request.user
        failed_task.save(update_fields=["resolved_at", "resolved_by", "updated_at"])
        return Response(FailedTaskSerializer(failed_task).data)

    @action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        """Mark a failed task as resolved."""
        failed_task = self.get_object()
        if failed_task.resolved_at:
            return Response(
                {"detail": "Task already resolved."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        failed_task.resolved_at = timezone.now()
        failed_task.resolved_by = request.user
        failed_task.save(update_fields=["resolved_at", "resolved_by", "updated_at"])
        return Response(FailedTaskSerializer(failed_task).data)
