"""Property-based tests for Category path resolution.

# Feature: catalog-batch-ingestion, Property 1: Category path resolution
"""
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.extra.django import TestCase

from apps.catalog.models import Category
from apps.identity.models import BrandAccount


# A valid category name: non-empty after stripping, and free of the ' > '
# separator so the join is unambiguous.
def _valid_name(name):
    stripped = name.strip()
    return bool(stripped) and " > " not in name


# Exclude the NUL byte (0x00): PostgreSQL text columns cannot store it, so it is
# not a valid category name at the storage layer, not a path-resolution concern.
category_name = st.text(
    alphabet=st.characters(blacklist_characters="\x00"),
    min_size=1,
    max_size=40,
).filter(_valid_name)

# A linear parent chain of 1..6 category names (root first, leaf last).
name_chain = st.lists(category_name, min_size=1, max_size=6)


class CategoryPathPropertyTests(TestCase):
    """Property 1: category_path() is the root-first ancestor chain joined by
    ' > ' with the leaf last, and top_category() is the root ancestor name.

    Validates: Requirements 1.5, 3.2
    """

    @classmethod
    def setUpTestData(cls):
        cls.brand = BrandAccount.objects.create(
            name="PBT Brand", slug="pbt-category-path-brand"
        )

    @settings(max_examples=100, deadline=None)
    @given(names=name_chain)
    def test_category_path_and_top_category(self, names):
        """For an arbitrary-depth linear chain of category names, the leaf's
        category_path() equals ' > '.join(names) and top_category() == names[0].
        Every node's path equals the join of its own ancestor prefix.
        """
        # hypothesis.extra.django.TestCase runs each example in its own
        # transaction that is rolled back, so rows do not leak between examples.
        parent = None
        nodes = []
        for name in names:
            node = Category.objects.create(
                brand_account=self.brand, parent=parent, name=name
            )
            nodes.append(node)
            parent = node

        leaf = nodes[-1]
        self.assertEqual(leaf.category_path(), " > ".join(names))
        self.assertEqual(leaf.top_category(), names[0])

        # Each node's path is the join of its own ancestor prefix, and every
        # node shares the same root ancestor name.
        for depth, node in enumerate(nodes):
            self.assertEqual(node.category_path(), " > ".join(names[: depth + 1]))
            self.assertEqual(node.top_category(), names[0])
