# Feature: custom-user-roles, Property 2: Name Validation
"""PBT: name accepted iff matches ^[a-zA-Z0-9 _-]+$, len 1-100, not a fixed role name."""
import re

import pytest
from django.core.exceptions import ValidationError
from hypothesis import given, settings as h_settings
from hypothesis import strategies as st

from apps.rbac.constants import VALID_ROLE_NAMES
from apps.rbac.services import CustomRoleService
from apps.rbac.tests.factories import BrandAccountFactory, UserFactory

NAME_REGEX = re.compile(r"^[a-zA-Z0-9 _-]+$")


@pytest.mark.django_db(transaction=True)
class TestNameValidation:

    @h_settings(max_examples=10, deadline=None)
    @given(name=st.text(min_size=0, max_size=120))
    def test_name_validation_property(self, name):
        brand = BrandAccountFactory()
        should_accept = (
            bool(name)
            and len(name) <= 100
            and NAME_REGEX.match(name) is not None
            and name not in VALID_ROLE_NAMES
            and name.lower().replace(" ", "_") not in VALID_ROLE_NAMES
        )

        try:
            CustomRoleService.validate_role_name(name, brand)
            accepted = True
        except (ValidationError, Exception):
            accepted = False

        assert accepted == should_accept, f"name={repr(name)}, expected_accept={should_accept}, got={accepted}"
