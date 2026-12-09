"""Unit tests for Category.category_path() and Category.top_category()."""
from django.test import TestCase

from apps.catalog.models import Category
from apps.identity.models import BrandAccount


class CategoryPathTests(TestCase):
    """Verify category_path() and top_category() across nested trees."""

    @classmethod
    def setUpTestData(cls):
        cls.brand = BrandAccount.objects.create(name="Test Brand", slug="test-brand-catpath")

        # Tree 1: Shoes > Sneakers
        cls.shoes = Category.objects.create(brand_account=cls.brand, name="Shoes")
        cls.sneakers = Category.objects.create(
            brand_account=cls.brand, parent=cls.shoes, name="Sneakers"
        )

        # Tree 2: Coffee > Americano (sibling subtree under a different root)
        cls.coffee = Category.objects.create(brand_account=cls.brand, name="Coffee")
        cls.americano = Category.objects.create(
            brand_account=cls.brand, parent=cls.coffee, name="Americano"
        )

        # Deeper tree: Shoes > Sneakers > Running
        cls.running = Category.objects.create(
            brand_account=cls.brand, parent=cls.sneakers, name="Running"
        )

    def test_root_category_path_is_own_name(self):
        self.assertEqual(self.shoes.category_path(), "Shoes")

    def test_two_level_category_path(self):
        self.assertEqual(self.sneakers.category_path(), "Shoes > Sneakers")

    def test_second_tree_two_level_category_path(self):
        self.assertEqual(self.americano.category_path(), "Coffee > Americano")

    def test_three_level_category_path_root_first(self):
        self.assertEqual(self.running.category_path(), "Shoes > Sneakers > Running")

    def test_root_top_category_is_itself(self):
        self.assertEqual(self.shoes.top_category(), "Shoes")

    def test_leaf_top_category_is_root_ancestor(self):
        self.assertEqual(self.sneakers.top_category(), "Shoes")

    def test_deep_leaf_top_category_is_root_ancestor(self):
        self.assertEqual(self.running.top_category(), "Shoes")

    def test_second_tree_leaf_top_category(self):
        self.assertEqual(self.americano.top_category(), "Coffee")
