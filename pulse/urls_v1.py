"""Pulse API v1 URL configuration.

Consolidates all app includes under a single versioned module.
Referenced from pulse/urls.py via path("api/v1/", include("pulse.urls_v1")).
"""
from django.urls import include, path

urlpatterns = [
    # Core apps
    path("identity/", include("apps.identity.urls")),
    path("rbac/", include("apps.rbac.urls")),
    path("intents/", include("apps.intent.urls")),
    path("catalog/", include("apps.catalog.urls")),
    path("offers/", include("apps.offer.urls")),
    path("transactions/", include("apps.transaction.urls")),
    path("notifications/", include("apps.notification.urls")),
    path("analytics/", include("apps.analytics.urls")),
    path("ai/", include("apps.ai_service.urls")),
    path("gifting/", include("apps.gifting.urls")),
    path("subscriptions/", include("apps.subscription.urls")),
    path("tracking/", include("apps.tracking.urls")),
    path("scheduler/", include("apps.scheduler.urls")),
    # WBS-08: Mobile API endpoints
    path("devices/", include("apps.notification.urls")),
    path("config/", include("apps.mobile.urls")),
    path("auth/", include("apps.identity.auth_urls")),
]
