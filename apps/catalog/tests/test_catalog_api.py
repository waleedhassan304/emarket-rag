"""DRF APIClient tests for Category/Product CRUD, org scoping, and soft-delete.

Covers task 8.3 (Requirements 1.3, 1.4, 9.2):
- create/retrieve/update/delete for Category and Product
- org scoping: a user for brand A cannot see brand B's records (404/empty)
- DELETE category with children or products returns 409
- DELETE product returns 204 and soft-deletes (deleted_at set, excluded from
  Product.objects, present in Product.all_objects)

Endpoints are mounted at /api/v1/catalog/ via CategoryViewSet / ProductViewSet.
Views scope by ``request.brand_account`` (resolved by RBACMiddleware from the
``X-Brand-Account-ID`` header) and require ``IsAuthenticated``.
"""
from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.catalog.models import Category, Product
from apps.identity.models import BrandAccount, Outlet

User = get_user_model()

CATEGORIES_URL = "/api/v1/catalog/categories/"
PRODUCTS_URL = "/api/v1/catalog/products/"


def _category_detail(pk):
    return f"{CATEGORIES_URL}{pk}/"


def _product_detail(pk):
    return f"{PRODUCTS_URL}{pk}/"


def _results(body):
    """Return the list of records from an enveloped/paginated or plain list.

    The project's default pagination (``EnvelopePagination``) wraps list
    responses as ``{"data": [...], "meta": {...}, "errors": null}``.
    """
    if isinstance(body, dict):
        if "data" in body:
            return body["data"]
        if "results" in body:
            return body["results"]
    return body


class CatalogAPITestBase(APITestCase):
    """Shared fixtures: two brands with users and outlets for scoping tests."""

    def setUp(self):
        super().setUp()
        # Brand A
        self.owner_a = User.objects.create_user(
            email="owner_a@test.com", password="pass12345", role=User.ROLE_ADMIN
        )
        self.brand_a = BrandAccount.objects.create(
            name="Brand A", slug="brand-a", owner=self.owner_a, is_active=True
        )
        self.outlet_a = self._make_outlet(self.brand_a, "outlet-a")

        # Brand B
        self.owner_b = User.objects.create_user(
            email="owner_b@test.com", password="pass12345", role=User.ROLE_ADMIN
        )
        self.brand_b = BrandAccount.objects.create(
            name="Brand B", slug="brand-b", owner=self.owner_b, is_active=True
        )
        self.outlet_b = self._make_outlet(self.brand_b, "outlet-b")

        self.client = APIClient()

    def _make_outlet(self, brand_account, label):
        outlet_user = User.objects.create_user(
            email=f"{label}@test.com", password="pass12345", role=User.ROLE_OUTLET
        )
        return Outlet.objects.create(
            brand_account=brand_account,
            user=outlet_user,
            name=f"Outlet {label}",
            phone="1234567890",
            address="123 Test St",
        )

    def _auth(self, user, brand):
        """Authenticate the client and set the brand context header.

        Mirrors the established APIClient pattern: force_authenticate for the
        user and the X-Brand-Account-ID header so RBACMiddleware resolves
        ``request.brand_account``.
        """
        self.client.force_authenticate(user=user)
        self.client.credentials(HTTP_X_BRAND_ACCOUNT_ID=str(brand.id))


class CategoryCRUDTests(CatalogAPITestBase):
    def test_create_category(self):
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.post(CATEGORIES_URL, {"name": "Shoes"}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.json()["name"], "Shoes")
        # brand_account resolved from context, never from client input
        self.assertEqual(str(self.brand_a.id), resp.json()["brand_account"])
        self.assertTrue(
            Category.objects.filter(
                id=resp.json()["id"], brand_account=self.brand_a
            ).exists()
        )

    def test_retrieve_category(self):
        category = Category.objects.create(brand_account=self.brand_a, name="Shoes")
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.get(_category_detail(category.id))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.json()["id"], str(category.id))

    def test_update_category(self):
        category = Category.objects.create(brand_account=self.brand_a, name="Shoes")
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.patch(
            _category_detail(category.id), {"name": "Footwear"}, format="json"
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        category.refresh_from_db()
        self.assertEqual(category.name, "Footwear")

    def test_delete_leaf_category(self):
        category = Category.objects.create(brand_account=self.brand_a, name="Shoes")
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.delete(_category_detail(category.id))
        self.assertEqual(resp.status_code, status.HTTP_204_NO_CONTENT)
        # soft-deleted: excluded from objects, present in all_objects
        self.assertFalse(Category.objects.filter(id=category.id).exists())
        self.assertTrue(Category.all_objects.filter(id=category.id).exists())

    def test_list_scoped_to_brand(self):
        Category.objects.create(brand_account=self.brand_a, name="A Shoes")
        Category.objects.create(brand_account=self.brand_b, name="B Shoes")
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.get(CATEGORIES_URL)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        names = [c["name"] for c in _results(resp.json())]
        self.assertIn("A Shoes", names)
        self.assertNotIn("B Shoes", names)


class CategoryOrgScopingTests(CatalogAPITestBase):
    def test_cannot_retrieve_other_brand_category(self):
        category_b = Category.objects.create(brand_account=self.brand_b, name="Secret")
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.get(_category_detail(category_b.id))
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_cannot_update_other_brand_category(self):
        category_b = Category.objects.create(brand_account=self.brand_b, name="Secret")
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.patch(
            _category_detail(category_b.id), {"name": "Hacked"}, format="json"
        )
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_cannot_delete_other_brand_category(self):
        category_b = Category.objects.create(brand_account=self.brand_b, name="Secret")
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.delete(_category_detail(category_b.id))
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(Category.objects.filter(id=category_b.id).exists())


class CategoryDeleteConflictTests(CatalogAPITestBase):
    def test_delete_category_with_child_returns_409(self):
        parent = Category.objects.create(brand_account=self.brand_a, name="Shoes")
        Category.objects.create(
            brand_account=self.brand_a, name="Sneakers", parent=parent
        )
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.delete(_category_detail(parent.id))
        self.assertEqual(resp.status_code, status.HTTP_409_CONFLICT)
        # not deleted
        self.assertTrue(Category.objects.filter(id=parent.id).exists())

    def test_delete_category_with_product_returns_409(self):
        category = Category.objects.create(brand_account=self.brand_a, name="Shoes")
        Product.objects.create(
            brand_account=self.brand_a,
            outlet=self.outlet_a,
            category=category,
            name="Sneaker",
            external_key="sk-1",
        )
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.delete(_category_detail(category.id))
        self.assertEqual(resp.status_code, status.HTTP_409_CONFLICT)
        self.assertTrue(Category.objects.filter(id=category.id).exists())


class ProductCRUDTests(CatalogAPITestBase):
    def _payload(self, **overrides):
        payload = {
            "outlet": str(self.outlet_a.id),
            "name": "Sneaker",
            "external_key": "sk-1",
            "in_stock": True,
            "attributes": {"material": "leather"},
        }
        payload.update(overrides)
        return payload

    def test_create_product(self):
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.post(PRODUCTS_URL, self._payload(), format="json")
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(str(self.brand_a.id), resp.json()["brand_account"])
        self.assertTrue(
            Product.objects.filter(
                id=resp.json()["id"], brand_account=self.brand_a
            ).exists()
        )

    def test_retrieve_product(self):
        product = Product.objects.create(
            brand_account=self.brand_a,
            outlet=self.outlet_a,
            name="Sneaker",
            external_key="sk-1",
        )
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.get(_product_detail(product.id))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.json()["id"], str(product.id))

    def test_update_product(self):
        product = Product.objects.create(
            brand_account=self.brand_a,
            outlet=self.outlet_a,
            name="Sneaker",
            external_key="sk-1",
        )
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.patch(
            _product_detail(product.id), {"name": "Runner"}, format="json"
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        product.refresh_from_db()
        self.assertEqual(product.name, "Runner")

    def test_delete_product_soft_deletes(self):
        product = Product.objects.create(
            brand_account=self.brand_a,
            outlet=self.outlet_a,
            name="Sneaker",
            external_key="sk-1",
        )
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.delete(_product_detail(product.id))
        self.assertEqual(resp.status_code, status.HTTP_204_NO_CONTENT)
        # excluded from objects manager, present in all_objects with deleted_at set
        self.assertFalse(Product.objects.filter(id=product.id).exists())
        deleted = Product.all_objects.get(id=product.id)
        self.assertIsNotNone(deleted.deleted_at)

    def test_list_scoped_to_brand(self):
        Product.objects.create(
            brand_account=self.brand_a,
            outlet=self.outlet_a,
            name="A Sneaker",
            external_key="sk-a",
        )
        Product.objects.create(
            brand_account=self.brand_b,
            outlet=self.outlet_b,
            name="B Sneaker",
            external_key="sk-b",
        )
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.get(PRODUCTS_URL)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        names = [p["name"] for p in _results(resp.json())]
        self.assertIn("A Sneaker", names)
        self.assertNotIn("B Sneaker", names)


class ProductOrgScopingTests(CatalogAPITestBase):
    def _product_b(self):
        return Product.objects.create(
            brand_account=self.brand_b,
            outlet=self.outlet_b,
            name="Secret",
            external_key="sk-b",
        )

    def test_cannot_retrieve_other_brand_product(self):
        product_b = self._product_b()
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.get(_product_detail(product_b.id))
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_cannot_update_other_brand_product(self):
        product_b = self._product_b()
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.patch(
            _product_detail(product_b.id), {"name": "Hacked"}, format="json"
        )
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_cannot_delete_other_brand_product(self):
        product_b = self._product_b()
        self._auth(self.owner_a, self.brand_a)
        resp = self.client.delete(_product_detail(product_b.id))
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(Product.objects.filter(id=product_b.id).exists())


class CatalogAuthTests(CatalogAPITestBase):
    def test_unauthenticated_categories_rejected(self):
        resp = self.client.get(CATEGORIES_URL)
        self.assertIn(
            resp.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )

    def test_unauthenticated_products_rejected(self):
        resp = self.client.get(PRODUCTS_URL)
        self.assertIn(
            resp.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )
