from django.urls import path

from apps.notification.views import DeviceRegisterAPIView

urlpatterns = [
    path("register/", DeviceRegisterAPIView.as_view(), name="device-register"),
]
