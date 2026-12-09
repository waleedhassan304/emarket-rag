"""Pulse URL Configuration."""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

urlpatterns = [
    # Admin
    path("admin/", admin.site.urls),
    # Health check (outside /api/ for maintenance mode exclusion)
    path("health/", include("apps.core.urls")),
    # Brand portal UI (server-rendered)
    path("portal/", include("apps.brand_portal_ui.web_urls")),
    # API v1 (consolidated in urls_v1.py)
    path("api/v1/", include("pulse.urls_v1")),
]

# API Documentation (disabled in production)
if getattr(settings, "ENVIRONMENT", "development") != "production":
    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
        path("api/docs/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    ]

if settings.DEBUG:
    import debug_toolbar

    urlpatterns += [path("__debug__/", include(debug_toolbar.urls))]
