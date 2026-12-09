"""Mobile lifecycle URL configuration."""
from django.urls import path

from apps.mobile.views import MobileConfigAPIView

urlpatterns = [
    path("", MobileConfigAPIView.as_view(), name="mobile-config"),
]
