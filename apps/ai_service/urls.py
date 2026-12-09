from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.ai_service.views import (
    BatchEmbedIngestAPIView,
    FullMirrorSyncAPIView,
    IndexPushAPIView,
    IngestionRunViewSet,
    RecommenderQueryAPIView,
)

router = DefaultRouter()
router.register(r"ingestion/runs", IngestionRunViewSet, basename="ingestion-run")

urlpatterns = [
    path(
        "ingestion/batch/",
        BatchEmbedIngestAPIView.as_view(),
        name="ingestion-batch",
    ),
    path(
        "ingestion/runs/<uuid:pk>/push/",
        IndexPushAPIView.as_view(),
        name="ingestion-run-push",
    ),
    path(
        "ingestion/full-mirror-sync/",
        FullMirrorSyncAPIView.as_view(),
        name="ingestion-full-mirror-sync",
    ),
    path(
        "recommendations/query/",
        RecommenderQueryAPIView.as_view(),
        name="recommender-query",
    ),
    path("", include(router.urls)),
]
