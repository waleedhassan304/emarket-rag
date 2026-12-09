"""Core URL patterns."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import FailedTaskViewSet, HealthCheckView, LivenessView, ReadinessView

router = DefaultRouter()
router.register(r"admin/failed-tasks", FailedTaskViewSet, basename="failed-tasks")

urlpatterns = [
    path("", HealthCheckView.as_view(), name="health-check"),
    path("live", LivenessView.as_view(), name="health-live"),
    path("ready", ReadinessView.as_view(), name="health-ready"),
    path("", include(router.urls)),
]
