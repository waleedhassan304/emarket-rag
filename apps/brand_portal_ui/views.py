"""Session-guarded template views for the brand portal UI.

These views drive the *existing* auth, MFA, JWT and ingestion primitives; they
do not reimplement any of them. The browser flow is:

    login (email+password) -> MFA (6-digit TOTP) -> products (enter + submit)
    -> run status.

Auth handshake mirrors ``apps.identity.views.LoginAPIView`` /
``MFAVerifyAPIView`` semantics, reusing their signed ``mfa_token`` helpers,
``TOTPService`` and ``PulseTokenObtainSerializer``. Tokens are stashed in the
Django session; the brand context (``brand_account_id``) is always resolved
server-side from the verified user and never taken from the form.
"""

import logging

from django.contrib.auth import authenticate
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from rest_framework.exceptions import ValidationError

from apps.ai_service.connection import embedding_available
from apps.ai_service.models import IngestionRun
from apps.ai_service.services import BatchStagingError, stage_and_enqueue_batch
from apps.identity.models import BrandAccount, TOTPDevice, User
from apps.identity.serializers import PulseTokenObtainSerializer
from apps.identity.services.brute_force import BruteForceGuard
from apps.identity.services.mfa import TOTPService
from apps.identity.views import (
    _create_mfa_token,
    _get_client_ip,
    _verify_mfa_token,
)

from .adapters import product_rows_to_batch_items
from .forms import LoginForm, MFAForm, ProductEntryFormSet

logger = logging.getLogger("pulse.auth")


def _session_brand_account(request):
    """Resolve the session's ``BrandAccount`` server-side, or ``None``.

    Requires both an ``access_token`` and a ``brand_account_id`` in the
    session (set on MFA success). The brand is looked up by the stored id; it
    is never taken from request input.
    """
    if not request.session.get("access_token"):
        return None
    brand_account_id = request.session.get("brand_account_id")
    if not brand_account_id:
        return None
    return BrandAccount.objects.filter(id=brand_account_id).first()


class LoginView(View):
    """Email+password login. Brand/admin users are sent to the MFA step."""

    def get(self, request, *args, **kwargs):
        return render(
            request,
            "brand_portal_ui/login.html",
            {"form": LoginForm()},
        )

    def post(self, request, *args, **kwargs):
        form = LoginForm(request.POST)
        if not form.is_valid():
            return render(
                request, "brand_portal_ui/login.html", {"form": form}
            )

        email = form.cleaned_data["email"]
        password = form.cleaned_data["password"]
        ip = _get_client_ip(request)

        guard = BruteForceGuard()
        is_locked, retry_after = guard.check_lockout(email, ip)
        if is_locked:
            return render(
                request,
                "brand_portal_ui/login.html",
                {
                    "form": form,
                    "error": "Too many login attempts. Please try again later.",
                },
            )

        # Same authentication semantics as LoginAPIView: primary auth backend,
        # then fall back to a case-insensitive email/username lookup.
        user = authenticate(request, username=email, password=password)
        if user is None:
            target_user = User.objects.filter(
                Q(email__iexact=email) | Q(username__iexact=email)
            ).first()
            if target_user and target_user.check_password(password):
                user = target_user

        if user is None:
            guard.record_failure(email, ip)
            return render(
                request,
                "brand_portal_ui/login.html",
                {"form": form, "error": "Invalid credentials."},
            )

        guard.reset(email)

        # This portal is for brand/admin owners, who must complete MFA.
        if user.role not in (User.ROLE_BRAND, User.ROLE_ADMIN):
            return render(
                request,
                "brand_portal_ui/login.html",
                {"form": form, "error": "This portal requires a brand account."},
            )

        request.session["mfa_token"] = _create_mfa_token(user.id)
        return redirect("brand_portal_ui:mfa")


class MFAView(View):
    """Verify the 6-digit TOTP code and mint a session-scoped JWT."""

    def get(self, request, *args, **kwargs):
        if not request.session.get("mfa_token"):
            return redirect("brand_portal_ui:login")
        return render(request, "brand_portal_ui/mfa.html", {"form": MFAForm()})

    def post(self, request, *args, **kwargs):
        mfa_token = request.session.get("mfa_token")
        if not mfa_token:
            return redirect("brand_portal_ui:login")

        form = MFAForm(request.POST)
        if not form.is_valid():
            return render(request, "brand_portal_ui/mfa.html", {"form": form})

        code = form.cleaned_data["code"]

        user_id = _verify_mfa_token(mfa_token)
        if user_id is None:
            request.session.pop("mfa_token", None)
            return redirect("brand_portal_ui:login")

        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            request.session.pop("mfa_token", None)
            return redirect("brand_portal_ui:login")

        try:
            totp_device = user.totp_device
        except TOTPDevice.DoesNotExist:
            return render(
                request,
                "brand_portal_ui/mfa.html",
                {"form": form, "error": "MFA is not enrolled for this account."},
            )

        totp_service = TOTPService()

        is_locked, retry_after = totp_service.check_rate_limit(totp_device)
        if is_locked:
            return render(
                request,
                "brand_portal_ui/mfa.html",
                {
                    "form": form,
                    "error": "Too many failed MFA attempts. Please try again later.",
                },
            )

        if not totp_service.verify_code(totp_device.secret, code):
            totp_service.record_failed_attempt(totp_device)
            return render(
                request,
                "brand_portal_ui/mfa.html",
                {"form": form, "error": "Invalid verification code."},
            )

        if not totp_device.is_confirmed:
            totp_device.is_confirmed = True
            totp_device.save(update_fields=["is_confirmed"])
        totp_service.reset_failed_attempts(totp_device)

        # Resolve the brand server-side from the verified user (owner relation),
        # the same relation PulseTokenObtainSerializer uses for its claim.
        brand = user.owned_brands.first()
        if brand is None:
            return render(
                request,
                "brand_portal_ui/mfa.html",
                {"form": form, "error": "No brand account is linked to this user."},
            )

        token = PulseTokenObtainSerializer.get_token(user)
        request.session["access_token"] = str(token.access_token)
        request.session["brand_account_id"] = str(brand.id)
        request.session.pop("mfa_token", None)

        return redirect("brand_portal_ui:products")


class ProductsView(View):
    """Enter products and submit them into the batch ingestion pipeline."""

    def get(self, request, *args, **kwargs):
        brand_account = _session_brand_account(request)
        if brand_account is None:
            return redirect("brand_portal_ui:login")

        context = self._base_context(brand_account)
        context["formset"] = ProductEntryFormSet()
        return render(request, "brand_portal_ui/products.html", context)

    def post(self, request, *args, **kwargs):
        brand_account = _session_brand_account(request)
        if brand_account is None:
            return redirect("brand_portal_ui:login")

        # Honest availability: mirror the API 503, no false success.
        if not embedding_available():
            context = self._base_context(brand_account)
            context["formset"] = ProductEntryFormSet(request.POST)
            context["unavailable_reason"] = (
                "The embedding service is not available. Product ingestion is "
                "disabled until it is reachable again."
            )
            return render(request, "brand_portal_ui/products.html", context)

        formset = ProductEntryFormSet(request.POST)
        if not formset.is_valid():
            context = self._base_context(brand_account)
            context["formset"] = formset
            return render(request, "brand_portal_ui/products.html", context)

        rows = [f.cleaned_data for f in formset if f.cleaned_data]

        try:
            items = product_rows_to_batch_items(brand_account, rows)
        except ValidationError as exc:
            context = self._base_context(brand_account)
            context["formset"] = formset
            context["error"] = str(exc.detail if hasattr(exc, "detail") else exc)
            return render(request, "brand_portal_ui/products.html", context)

        try:
            run = stage_and_enqueue_batch(brand_account, items)
        except BatchStagingError as exc:
            context = self._base_context(brand_account)
            context["formset"] = formset
            context["error"] = f"Failed to stage the batch for ingestion: {exc}"
            return render(request, "brand_portal_ui/products.html", context)

        return redirect("brand_portal_ui:run_status", run_id=run.id)

    def _base_context(self, brand_account):
        """Shared context: brand-scoped recent runs, logout nav, availability."""
        recent_runs = IngestionRun.objects.filter(
            brand_account=brand_account
        ).order_by("-created_at")[:10]
        context = {
            "recent_runs": recent_runs,
            "show_logout": True,
        }
        if not embedding_available():
            context["unavailable_reason"] = (
                "The embedding service is not available. Product ingestion is "
                "disabled until it is reachable again."
            )
        return context


class RunStatusView(View):
    """Show a single ingestion run, scoped to the session brand (isolation)."""

    def get(self, request, run_id, *args, **kwargs):
        brand_account = _session_brand_account(request)
        if brand_account is None:
            return redirect("brand_portal_ui:login")

        # A run belonging to another brand must 404 (Property 1).
        run = get_object_or_404(
            IngestionRun, id=run_id, brand_account_id=brand_account.id
        )
        return render(
            request,
            "brand_portal_ui/run_status.html",
            {"run": run, "show_logout": True},
        )


class LogoutView(View):
    """Clear the session and return to the login page."""

    def post(self, request, *args, **kwargs):
        request.session.flush()
        return redirect("brand_portal_ui:login")
