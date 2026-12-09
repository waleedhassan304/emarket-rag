from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.catalog.views import CatalogImportAPIView, CategoryViewSet, ProductViewSet

router = DefaultRouter()
router.register(r"categories", CategoryViewSet, basename="category")
router.register(r"products", ProductViewSet, basename="product")

urlpatterns = [
    path("import/", CatalogImportAPIView.as_view(), name="catalog-import"),
    path("", include(router.urls)),
]
