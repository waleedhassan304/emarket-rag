"""URL configuration simulating production environment (no doc endpoints)."""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    # Admin
    path("admin/", admin.site.urls),
    # Health check
    path("health/", include("apps.core.urls")),
    # API v1
    path("api/v1/identity/", include("apps.identity.urls")),
    path("api/v1/rbac/", include("apps.rbac.urls")),
    path("api/v1/intents/", include("apps.intent.urls")),
    path("api/v1/catalog/", include("apps.catalog.urls")),
    path("api/v1/offers/", include("apps.offer.urls")),
    path("api/v1/transactions/", include("apps.transaction.urls")),
    path("api/v1/notifications/", include("apps.notification.urls")),
    path("api/v1/analytics/", include("apps.analytics.urls")),
    path("api/v1/ai/", include("apps.ai_service.urls")),
    path("api/v1/gifting/", include("apps.gifting.urls")),
    path("api/v1/subscriptions/", include("apps.subscription.urls")),
    path("api/v1/tracking/", include("apps.tracking.urls")),
    path("api/v1/scheduler/", include("apps.scheduler.urls")),
    # No API documentation endpoints (simulates production)
]
