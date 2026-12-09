from django.urls import path

from . import views

app_name = "brand_portal_ui"

urlpatterns = [
    path("login/", views.LoginView.as_view(), name="login"),
    path("mfa/", views.MFAView.as_view(), name="mfa"),
    path("products/", views.ProductsView.as_view(), name="products"),
    path("runs/<uuid:run_id>/", views.RunStatusView.as_view(), name="run_status"),
    path("logout/", views.LogoutView.as_view(), name="logout"),
]
