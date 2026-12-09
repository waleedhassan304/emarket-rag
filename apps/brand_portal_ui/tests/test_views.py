"""View tests for the brand portal UI (Django test client).

Covers three concerns from Task 14:

1. Auth guard: an unauthenticated GET of ``/portal/products/`` redirects to
   the login page (the session has no ``access_token``/``brand_account_id``).
2. Login -> MFA -> Products happy path, driving the real login POST to set the
   signed ``mfa_token`` in the session, then patching TOTP verification for the
   MFA POST so a JWT is minted and ``access_token`` + ``brand_account_id`` land
   in the session; the products page then returns 200.
3. Server-side brand resolution (Property 1): a products POST that also carries
   a bogus ``brand``/``brand_account_id`` field still calls
   ``stage_and_enqueue_batch`` with the SESSION brand, never the form value.

All external/auth-heavy pieces are mocked: no real TOTP secret verification, no
JWT crypto dependency for the products tests (session is seeded directly), and
no GCS/Celery — ``stage_and_enqueue_batch`` and ``embedding_available`` are
patched.
"""
import uuid
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from apps.ai_service.models import IngestionRun
from apps.identity.models import BrandAccount, TOTPDevice, User


class _PortalTestBase(TestCase):
    """Shared setup: a gate-clean brand owner with a confirmed TOTP device."""

    def setUp(self):
        self.password = "portal-pass-123"
        self.owner = User.objects.create_user(
            username="brand_owner",
            email="owner@brand.test",
            password=self.password,
            role=User.ROLE_BRAND,
            requires_password_reset=False,
        )
        self.brand = BrandAccount.objects.create(
            name="BrewHaus",
            slug=f"brewhaus-{uuid.uuid4().hex[:8]}",
            owner=self.owner,
            onboarding_status=BrandAccount.ONBOARDING_APPROVED,
            outlets_configured=True,
        )
        # A confirmed TOTP device so the MFA device lookup succeeds. The secret
        # is never actually verified — verify_code is patched in the MFA test.
        self.totp_device = TOTPDevice.objects.create(
            user=self.owner,
            secret="JBSWY3DPEHPK3PXP",
            is_confirmed=True,
        )

    def _seed_authenticated_session(self, brand=None):
        """Directly seed a post-MFA session (avoids re-driving auth)."""
        brand = brand or self.brand
        session = self.client.session
        session["access_token"] = "seeded-access-token"
        session["brand_account_id"] = str(brand.id)
        session.save()


class UnauthenticatedGuardTests(_PortalTestBase):
    """Concern 1: session missing tokens -> redirect to login."""

    def test_products_get_redirects_to_login_when_unauthenticated(self):
        response = self.client.get(reverse("brand_portal_ui:products"))

        self.assertRedirects(
            response,
            reverse("brand_portal_ui:login"),
            fetch_redirect_response=False,
        )


class LoginMfaProductsHappyPathTests(_PortalTestBase):
    """Concern 2: login -> MFA -> products, TOTP/JWT mocked as needed."""

    def test_login_sets_mfa_token_and_redirects_to_mfa(self):
        with patch(
            "apps.brand_portal_ui.views.BruteForceGuard"
        ) as mock_guard_cls:
            guard = mock_guard_cls.return_value
            guard.check_lockout.return_value = (False, 0)

            response = self.client.post(
                reverse("brand_portal_ui:login"),
                {"email": self.owner.email, "password": self.password},
            )

        self.assertRedirects(
            response,
            reverse("brand_portal_ui:mfa"),
            fetch_redirect_response=False,
        )
        self.assertTrue(self.client.session.get("mfa_token"))

    @patch("apps.brand_portal_ui.views.TOTPService.verify_code", return_value=True)
    def test_mfa_mints_token_and_redirects_to_products(self, _mock_verify):
        # First drive the real login POST to set a valid signed mfa_token.
        with patch("apps.brand_portal_ui.views.BruteForceGuard") as mock_guard_cls:
            mock_guard_cls.return_value.check_lockout.return_value = (False, 0)
            self.client.post(
                reverse("brand_portal_ui:login"),
                {"email": self.owner.email, "password": self.password},
            )
        self.assertTrue(self.client.session.get("mfa_token"))

        response = self.client.post(
            reverse("brand_portal_ui:mfa"),
            {"code": "123456"},
        )

        self.assertRedirects(
            response,
            reverse("brand_portal_ui:products"),
            fetch_redirect_response=False,
        )
        session = self.client.session
        self.assertTrue(session.get("access_token"))
        self.assertEqual(session.get("brand_account_id"), str(self.brand.id))
        self.assertIsNone(session.get("mfa_token"))

    @patch("apps.brand_portal_ui.views.embedding_available", return_value=True)
    def test_products_get_returns_200_when_authenticated(self, _mock_emb):
        self._seed_authenticated_session()

        response = self.client.get(reverse("brand_portal_ui:products"))

        self.assertEqual(response.status_code, 200)


class ServerSideBrandResolutionTests(_PortalTestBase):
    """Concern 3 / Property 1: brand comes from the session, never the form."""

    def _valid_formset_post_data(self, extra=None):
        """A single valid product row plus formset management fields."""
        data = {
            "form-TOTAL_FORMS": "1",
            "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "0",
            "form-MAX_NUM_FORMS": "1000",
            "form-0-name": "Cold Brew",
            "form-0-description": "Smooth and bold",
            "form-0-category_path": "Beverages > Coffee",
            "form-0-external_key": "SKU-1",
            "form-0-in_stock": "on",
            "form-0-attributes": "size: 12oz",
        }
        if extra:
            data.update(extra)
        return data

    @patch("apps.brand_portal_ui.views.stage_and_enqueue_batch")
    @patch("apps.brand_portal_ui.views.embedding_available", return_value=True)
    def test_post_uses_session_brand_not_form_supplied_brand(
        self, _mock_emb, mock_stage
    ):
        # A second brand whose id the attacker tries to smuggle via the form.
        other_owner = User.objects.create_user(
            username="other_owner",
            email="other@brand.test",
            password="x",
            role=User.ROLE_BRAND,
        )
        other_brand = BrandAccount.objects.create(
            name="Daily Grind",
            slug=f"daily-grind-{uuid.uuid4().hex[:8]}",
            owner=other_owner,
            onboarding_status=BrandAccount.ONBOARDING_APPROVED,
            outlets_configured=True,
        )

        run = IngestionRun.objects.create(
            brand_account=self.brand,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_BATCH_API,
            status=IngestionRun.STATUS_PENDING,
        )
        mock_stage.return_value = run

        self._seed_authenticated_session(brand=self.brand)

        # Bogus/extra brand fields in the POST that MUST be ignored.
        post_data = self._valid_formset_post_data(
            extra={
                "brand": str(other_brand.id),
                "brand_account_id": str(other_brand.id),
            }
        )
        response = self.client.post(
            reverse("brand_portal_ui:products"), post_data
        )

        self.assertRedirects(
            response,
            reverse("brand_portal_ui:run_status", kwargs={"run_id": run.id}),
            fetch_redirect_response=False,
        )

        # The ingestion service was called with the SESSION brand.
        mock_stage.assert_called_once()
        call_brand = mock_stage.call_args.args[0]
        self.assertEqual(call_brand.id, self.brand.id)
        self.assertNotEqual(call_brand.id, other_brand.id)


class EmbeddingAvailabilityGateTests(_PortalTestBase):
    """Regate (Requirement 7.4): ProductsView gates on ``embedding_available``.

    The embed-to-GCS portal path must succeed whenever embeddings are available,
    independent of the Vector Search index. So a POST succeeds (enqueues a run)
    when the store is unavailable but embedding IS available, and the page
    renders an ``unavailable_reason`` (and does NOT enqueue) when embedding is
    unavailable.
    """

    def _valid_formset_post_data(self):
        """A single valid product row plus formset management fields."""
        return {
            "form-TOTAL_FORMS": "1",
            "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "0",
            "form-MAX_NUM_FORMS": "1000",
            "form-0-name": "Cold Brew",
            "form-0-description": "Smooth and bold",
            "form-0-category_path": "Beverages > Coffee",
            "form-0-external_key": "SKU-1",
            "form-0-in_stock": "on",
            "form-0-attributes": "size: 12oz",
        }

    @patch("apps.brand_portal_ui.views.stage_and_enqueue_batch")
    @patch("apps.brand_portal_ui.views.embedding_available", return_value=True)
    def test_post_succeeds_when_store_unavailable_but_embedding_available(
        self, _mock_emb, mock_stage
    ):
        # Vector store unavailable is irrelevant to this path — the guard is
        # embedding_available(), which is True here, so the run enqueues.
        run = IngestionRun.objects.create(
            brand_account=self.brand,
            run_type=IngestionRun.RUN_TYPE_FULL,
            trigger_source=IngestionRun.TRIGGER_BATCH_API,
            status=IngestionRun.STATUS_PENDING,
        )
        mock_stage.return_value = run

        self._seed_authenticated_session(brand=self.brand)

        response = self.client.post(
            reverse("brand_portal_ui:products"),
            self._valid_formset_post_data(),
        )

        self.assertRedirects(
            response,
            reverse("brand_portal_ui:run_status", kwargs={"run_id": run.id}),
            fetch_redirect_response=False,
        )
        mock_stage.assert_called_once()

    @patch("apps.brand_portal_ui.views.stage_and_enqueue_batch")
    @patch("apps.brand_portal_ui.views.embedding_available", return_value=False)
    def test_post_blocked_and_renders_reason_when_embedding_unavailable(
        self, _mock_emb, mock_stage
    ):
        self._seed_authenticated_session(brand=self.brand)

        response = self.client.post(
            reverse("brand_portal_ui:products"),
            self._valid_formset_post_data(),
        )

        # Page re-renders (no redirect) with the embedding-service reason, and
        # no embed-to-GCS run is enqueued.
        self.assertEqual(response.status_code, 200)
        self.assertIn("unavailable_reason", response.context)
        self.assertIn(
            "embedding service", response.context["unavailable_reason"]
        )
        mock_stage.assert_not_called()

    @patch("apps.brand_portal_ui.views.embedding_available", return_value=False)
    def test_get_renders_reason_when_embedding_unavailable(self, _mock_emb):
        self._seed_authenticated_session(brand=self.brand)

        response = self.client.get(reverse("brand_portal_ui:products"))

        self.assertEqual(response.status_code, 200)
        self.assertIn("unavailable_reason", response.context)
        self.assertIn(
            "embedding service", response.context["unavailable_reason"]
        )
