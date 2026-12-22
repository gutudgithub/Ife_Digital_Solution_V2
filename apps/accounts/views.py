import logging
import smtplib
from io import BytesIO
from typing import cast
from urllib.parse import urlparse
from uuid import UUID

import segno
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordResetForm, SetPasswordForm
from django.contrib.auth.views import (
    LogoutView,
    PasswordChangeView,
    PasswordResetCompleteView,
    PasswordResetConfirmView,
    PasswordResetDoneView,
    PasswordResetView,
)
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST, require_safe
from django.views.generic import TemplateView

from apps.accounts.forms import (
    OwnerRegistrationForm,
    StaffInvitationAcceptanceForm,
    StaffInvitationForm,
    StaffMembershipForm,
)
from apps.accounts.models import StaffInvitation, User
from apps.accounts.services import (
    accept_staff_invitation,
    complete_owner_registration,
    create_staff_invitation,
    email_digest,
    owner_registration_preview,
    record_password_reset,
    resend_staff_invitation,
    revoke_staff_invitation,
    send_existing_account_email,
    send_owner_verification_email,
    send_staff_invitation_email,
    staff_invitation_preview,
    submit_owner_registration,
    update_staff_membership,
)
from apps.businesses.models import Branch, BusinessMembership, MembershipRole
from apps.businesses.types import TenantRequest
from apps.public_profiles.services import public_origin
from config.rate_limit import enforce_rate_limit, rate_limit

security_logger = logging.getLogger("ife.security")


class SecureLogoutView(LogoutView):
    def post(
        self,
        request: HttpRequest,
        *args: object,
        **kwargs: object,
    ) -> HttpResponse:
        response = super().post(request, *args, **kwargs)
        response.headers["Clear-Site-Data"] = '"cache"'
        return response


def _signed_in_elsewhere(request: HttpRequest) -> HttpResponse:
    """Never carry an account link into whoever is already signed in on this device."""
    response = render(request, "accounts/signed_in_elsewhere.html")
    response["Cache-Control"] = "private, no-store"
    return response


def _email_rate_limit(
    request: HttpRequest,
    *,
    scope: str,
    email: str,
) -> HttpResponse | None:
    return enforce_rate_limit(
        request,
        scope=f"{scope}:{email_digest(email)}",
        limit=settings.ONBOARDING_PUBLIC_RATE_LIMIT,
        window_seconds=settings.ONBOARDING_PUBLIC_RATE_LIMIT_WINDOW_SECONDS,
    )


def _delivery_failure(*, event: str, request: HttpRequest) -> None:
    security_logger.warning(
        "Account email delivery failed.",
        extra={
            "security_event": event,
            "request_path": request.path,
            "request_method": request.method,
            "response_status": 202,
            "actor_id": str(request.user.pk) if request.user.is_authenticated else None,
        },
    )


def _private_token_response[ResponseT: HttpResponseBase](response: ResponseT) -> ResponseT:
    response["Cache-Control"] = "private, no-store"
    response["Referrer-Policy"] = "origin"
    return response


def _private_account_response[ResponseT: HttpResponseBase](response: ResponseT) -> ResponseT:
    response["Cache-Control"] = "private, no-store"
    return response


def _owner_membership(request: HttpRequest) -> BusinessMembership:
    tenant_request = cast(TenantRequest, request)
    membership = tenant_request.active_membership
    if (
        membership is None
        or not membership.is_active
        or not membership.business.is_active
        or not membership.can_manage_staff_access
    ):
        raise PermissionDenied(_("Owner permission is required."))
    return membership


@require_http_methods(("GET", "POST"))
@rate_limit(
    scope="owner-registration-network",
    limit=lambda: settings.ONBOARDING_PUBLIC_RATE_LIMIT,
    window_seconds=lambda: settings.ONBOARDING_PUBLIC_RATE_LIMIT_WINDOW_SECONDS,
)
def owner_registration(request: HttpRequest) -> HttpResponse:
    if not settings.SELF_SERVICE_SIGNUP_ENABLED:
        raise Http404
    if request.user.is_authenticated:
        return _signed_in_elsewhere(request)
    form = OwnerRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = cast(str, form.cleaned_data["email"])
        blocked = _email_rate_limit(
            request,
            scope="owner-registration-email",
            email=email,
        )
        if blocked is not None:
            return blocked
        submission = submit_owner_registration(
            email=email,
            full_name=cast(str, form.cleaned_data["full_name"]),
            password=cast(str, form.cleaned_data["password1"]),
            business_name=cast(str, form.cleaned_data["business_name"]),
            branch_name=cast(str, form.cleaned_data["branch_name"]),
            terms_accepted=cast(bool, form.cleaned_data["terms_accepted"]),
        )
        if submission.registration is not None:
            try:
                send_owner_verification_email(
                    registration=submission.registration,
                    raw_token=submission.raw_token,
                )
            except (OSError, smtplib.SMTPException, ValidationError):
                _delivery_failure(event="owner_verification_email_failed", request=request)
        elif submission.existing_user is not None:
            try:
                send_existing_account_email(user=submission.existing_user)
            except (OSError, smtplib.SMTPException, ValidationError):
                _delivery_failure(event="existing_account_email_failed", request=request)
        return render(
            request,
            "accounts/owner_registration_submitted.html",
            status=202,
        )
    response = render(
        request,
        "accounts/owner_registration.html",
        {
            "form": form,
            "terms_version": settings.OPERATOR_TERMS_VERSION,
            "privacy_version": settings.OPERATOR_PRIVACY_VERSION,
        },
    )
    response["Cache-Control"] = "private, no-store"
    return response


@require_http_methods(("GET", "POST"))
@rate_limit(
    scope="owner-verification",
    limit=lambda: settings.ONBOARDING_PUBLIC_RATE_LIMIT,
    window_seconds=lambda: settings.ONBOARDING_PUBLIC_RATE_LIMIT_WINDOW_SECONDS,
)
def verify_owner_registration(
    request: HttpRequest,
    registration_id: UUID,
    raw_token: str,
) -> HttpResponse:
    preview = owner_registration_preview(
        registration_id=registration_id,
        raw_token=raw_token,
    )
    if preview is None:
        return _private_token_response(
            render(
                request,
                "accounts/token_invalid.html",
                {"action_name": _("owner registration")},
                status=400,
            )
        )
    if request.method == "POST":
        try:
            completed = complete_owner_registration(
                registration_id=registration_id,
                raw_token=raw_token,
            )
        except ValidationError:
            return _private_token_response(
                render(
                    request,
                    "accounts/token_invalid.html",
                    {"action_name": _("owner registration")},
                    status=400,
                )
            )
        login(
            request,
            completed.user,
            backend="django.contrib.auth.backends.ModelBackend",
        )
        request.session["active_business_id"] = str(completed.business.id)
        messages.success(request, _("Your business owner account is ready."))
        return redirect("dashboard")
    return _private_token_response(
        render(
            request,
            "accounts/owner_registration_verify.html",
            {"registration": preview},
        )
    )


@login_required
@require_safe
def staff_access_list(request: HttpRequest) -> HttpResponse:
    owner = _owner_membership(request)
    memberships = (
        BusinessMembership.objects.filter(business=owner.business)
        .exclude(role=MembershipRole.OWNER)
        .select_related("user", "assigned_branch")
        .order_by("user__full_name", "user__email")
    )
    invitations = StaffInvitation.objects.filter(business=owner.business).select_related(
        "assigned_branch"
    )
    response = render(
        request,
        "accounts/staff_access_list.html",
        {
            "memberships": memberships,
            "invitations": invitations,
        },
    )
    return _private_account_response(response)


@login_required
@require_http_methods(("GET", "POST"))
@rate_limit(
    scope="staff-invitation-create",
    limit=lambda: settings.STAFF_ACCESS_RATE_LIMIT,
    window_seconds=lambda: settings.STAFF_ACCESS_RATE_LIMIT_WINDOW_SECONDS,
)
def staff_invitation_create(request: HttpRequest) -> HttpResponse:
    owner = _owner_membership(request)
    form = StaffInvitationForm(
        request.POST or None,
        business=owner.business,
    )
    if request.method == "POST" and form.is_valid():
        try:
            submission = create_staff_invitation(
                actor=owner,
                email=cast(str, form.cleaned_data["email"]),
                full_name=cast(str, form.cleaned_data["full_name"]),
                intended_role=cast(str, form.cleaned_data["role"]),
                assigned_branch=cast(Branch | None, form.cleaned_data["assigned_branch"]),
                owner_note=cast(str, form.cleaned_data["owner_note"]),
            )
        except ValidationError as error:
            try:
                error_dict = error.message_dict
            except AttributeError:
                form.add_error(None, error)
            else:
                for field, field_errors in error_dict.items():
                    for field_error in field_errors:
                        form.add_error(field, field_error)
        else:
            try:
                send_staff_invitation_email(
                    invitation=submission.invitation,
                    raw_token=submission.raw_token,
                )
            except (OSError, smtplib.SMTPException, ValidationError):
                _delivery_failure(event="staff_invitation_email_failed", request=request)
                messages.warning(
                    request,
                    _(
                        "The invitation was recorded, but email delivery failed. "
                        "Use resend after email service is restored."
                    ),
                )
            else:
                messages.success(request, _("The staff invitation was sent."))
            return redirect("accounts:staff-access-list")
    response = render(
        request,
        "accounts/staff_invitation_form.html",
        {"form": form},
    )
    return _private_account_response(response)


@login_required
@require_POST
@rate_limit(
    scope="staff-invitation-resend",
    limit=lambda: settings.STAFF_ACCESS_RATE_LIMIT,
    window_seconds=lambda: settings.STAFF_ACCESS_RATE_LIMIT_WINDOW_SECONDS,
)
def staff_invitation_resend(
    request: HttpRequest,
    invitation_id: UUID,
) -> HttpResponse:
    owner = _owner_membership(request)
    try:
        submission = resend_staff_invitation(
            actor=owner,
            invitation_id=invitation_id,
        )
    except ValidationError as error:
        messages.error(request, error.messages[0])
    else:
        try:
            send_staff_invitation_email(
                invitation=submission.invitation,
                raw_token=submission.raw_token,
            )
        except (OSError, smtplib.SMTPException, ValidationError):
            _delivery_failure(event="staff_invitation_resend_failed", request=request)
            messages.error(request, _("Email delivery failed. The previous link is invalid."))
        else:
            messages.success(request, _("A new invitation link was sent."))
    return redirect("accounts:staff-access-list")


@login_required
@require_POST
@rate_limit(
    scope="staff-invitation-revoke",
    limit=lambda: settings.STAFF_ACCESS_RATE_LIMIT,
    window_seconds=lambda: settings.STAFF_ACCESS_RATE_LIMIT_WINDOW_SECONDS,
)
def staff_invitation_revoke(
    request: HttpRequest,
    invitation_id: UUID,
) -> HttpResponse:
    owner = _owner_membership(request)
    try:
        revoke_staff_invitation(actor=owner, invitation_id=invitation_id)
    except ValidationError as error:
        messages.error(request, error.messages[0])
    else:
        messages.success(request, _("The invitation was revoked."))
    return redirect("accounts:staff-access-list")


@require_http_methods(("GET", "POST"))
@rate_limit(
    scope="staff-invitation-accept",
    limit=lambda: settings.ONBOARDING_PUBLIC_RATE_LIMIT,
    window_seconds=lambda: settings.ONBOARDING_PUBLIC_RATE_LIMIT_WINDOW_SECONDS,
)
def staff_invitation_accept(
    request: HttpRequest,
    invitation_id: UUID,
    raw_token: str,
) -> HttpResponse:
    if request.user.is_authenticated:
        return _private_token_response(_signed_in_elsewhere(request))
    invitation = staff_invitation_preview(
        invitation_id=invitation_id,
        raw_token=raw_token,
    )
    if invitation is None:
        return _private_token_response(
            render(
                request,
                "accounts/token_invalid.html",
                {"action_name": _("staff invitation")},
                status=400,
            )
        )
    form = StaffInvitationAcceptanceForm(
        request.POST or None,
        invited_email=invitation.email,
        invited_full_name=invitation.intended_full_name,
    )
    if request.method == "POST" and form.is_valid():
        try:
            accepted = accept_staff_invitation(
                invitation_id=invitation_id,
                raw_token=raw_token,
                password=cast(str, form.cleaned_data["password1"]),
            )
        except ValidationError:
            return _private_token_response(
                render(
                    request,
                    "accounts/token_invalid.html",
                    {"action_name": _("staff invitation")},
                    status=400,
                )
            )
        login(
            request,
            accepted.user,
            backend="django.contrib.auth.backends.ModelBackend",
        )
        request.session["active_business_id"] = str(accepted.membership.business_id)
        messages.success(request, _("Your staff account is ready."))
        return redirect("dashboard")
    return _private_token_response(
        render(
            request,
            "accounts/staff_invitation_accept.html",
            {
                "form": form,
                "invitation": invitation,
            },
        )
    )


@login_required
@require_http_methods(("GET", "POST"))
@rate_limit(
    scope="staff-membership-update",
    limit=lambda: settings.STAFF_ACCESS_RATE_LIMIT,
    window_seconds=lambda: settings.STAFF_ACCESS_RATE_LIMIT_WINDOW_SECONDS,
)
def staff_membership_update(
    request: HttpRequest,
    membership_id: UUID,
) -> HttpResponse:
    owner = _owner_membership(request)
    membership = get_object_or_404(
        BusinessMembership.objects.select_related("user", "assigned_branch"),
        pk=membership_id,
        business=owner.business,
    )
    if membership.role == MembershipRole.OWNER:
        raise Http404
    form = StaffMembershipForm(
        request.POST or None,
        business=owner.business,
        initial={
            "role": membership.role,
            "assigned_branch": membership.assigned_branch_id,
            "is_active": membership.is_active,
        },
    )
    if request.method == "POST" and form.is_valid():
        try:
            update_staff_membership(
                actor=owner,
                membership_id=membership.id,
                role=cast(str, form.cleaned_data["role"]),
                assigned_branch=cast(Branch | None, form.cleaned_data["assigned_branch"]),
                is_active=cast(bool, form.cleaned_data["is_active"]),
                reason=cast(str, form.cleaned_data["reason"]),
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, _("Staff access was updated."))
            return redirect("accounts:staff-access-list")
    response = render(
        request,
        "accounts/staff_membership_form.html",
        {
            "form": form,
            "membership": membership,
        },
    )
    response["Cache-Control"] = "private, no-store"
    return response


class AccountPasswordChangeView(PasswordChangeView):
    template_name = "registration/password_change_form.html"
    success_url = reverse_lazy("accounts:password-change-done")

    def dispatch(
        self,
        request: HttpRequest,
        *args: object,
        **kwargs: object,
    ) -> HttpResponseBase:
        return _private_account_response(super().dispatch(request, *args, **kwargs))

    def post(
        self,
        request: HttpRequest,
        *args: object,
        **kwargs: object,
    ) -> HttpResponse:
        blocked = enforce_rate_limit(
            request,
            scope="password-change",
            limit=settings.STAFF_ACCESS_RATE_LIMIT,
            window_seconds=settings.STAFF_ACCESS_RATE_LIMIT_WINDOW_SECONDS,
        )
        if blocked is not None:
            return blocked
        return super().post(request, *args, **kwargs)


class AccountPasswordChangeDoneView(TemplateView):
    template_name = "registration/password_change_done.html"

    def dispatch(
        self,
        request: HttpRequest,
        *args: object,
        **kwargs: object,
    ) -> HttpResponseBase:
        return _private_account_response(super().dispatch(request, *args, **kwargs))


class AccountPasswordResetView(PasswordResetView):
    template_name = "registration/password_reset_form.html"
    email_template_name = "registration/password_reset_email.txt"
    subject_template_name = "registration/password_reset_subject.txt"
    success_url = reverse_lazy("accounts:password-reset-done")

    def dispatch(
        self,
        request: HttpRequest,
        *args: object,
        **kwargs: object,
    ) -> HttpResponseBase:
        return _private_account_response(super().dispatch(request, *args, **kwargs))

    def post(
        self,
        request: HttpRequest,
        *args: object,
        **kwargs: object,
    ) -> HttpResponse:
        if settings.EMAIL_BACKEND in {
            "django.core.mail.backends.dummy.EmailBackend",
            "django.core.mail.backends.console.EmailBackend",
        }:
            return self.render_to_response(self.get_context_data(), status=503)
        network_blocked = enforce_rate_limit(
            request,
            scope="password-reset-network",
            limit=settings.ONBOARDING_PUBLIC_RATE_LIMIT,
            window_seconds=settings.ONBOARDING_PUBLIC_RATE_LIMIT_WINDOW_SECONDS,
        )
        if network_blocked is not None:
            return network_blocked
        email = str(request.POST.get("email", ""))
        blocked = _email_rate_limit(
            request,
            scope="password-reset-email",
            email=email,
        )
        if blocked is not None:
            return blocked
        return super().post(request, *args, **kwargs)

    def form_valid(self, form: PasswordResetForm) -> HttpResponse:
        origin = urlparse(public_origin())
        form.save(
            domain_override=origin.netloc,
            subject_template_name=self.subject_template_name,
            email_template_name=self.email_template_name,
            use_https=origin.scheme == "https",
            token_generator=self.token_generator,
            from_email=self.from_email,
            request=self.request,
            html_email_template_name=self.html_email_template_name,
            extra_email_context=self.extra_email_context,
        )
        return redirect(self.get_success_url())


class AccountPasswordResetDoneView(PasswordResetDoneView):
    template_name = "registration/password_reset_done.html"

    def dispatch(
        self,
        request: HttpRequest,
        *args: object,
        **kwargs: object,
    ) -> HttpResponseBase:
        return _private_account_response(super().dispatch(request, *args, **kwargs))


class AccountPasswordResetConfirmView(PasswordResetConfirmView):
    template_name = "registration/password_reset_confirm.html"
    success_url = reverse_lazy("accounts:password-reset-complete")

    def dispatch(
        self,
        request: HttpRequest,
        *args: object,
        **kwargs: object,
    ) -> HttpResponse:
        response = cast(HttpResponse, super().dispatch(request, *args, **kwargs))
        return _private_token_response(response)

    def post(
        self,
        request: HttpRequest,
        *args: object,
        **kwargs: object,
    ) -> HttpResponse:
        blocked = enforce_rate_limit(
            request,
            scope="password-reset-confirm",
            limit=settings.ONBOARDING_PUBLIC_RATE_LIMIT,
            window_seconds=settings.ONBOARDING_PUBLIC_RATE_LIMIT_WINDOW_SECONDS,
        )
        if blocked is not None:
            return blocked
        return super().post(request, *args, **kwargs)

    def form_valid(self, form: SetPasswordForm) -> HttpResponse:
        user = cast(User, form.user)
        with transaction.atomic():
            response = super().form_valid(form)
            record_password_reset(user=user)
        return response


class AccountPasswordResetCompleteView(PasswordResetCompleteView):
    template_name = "registration/password_reset_complete.html"

    def dispatch(
        self,
        request: HttpRequest,
        *args: object,
        **kwargs: object,
    ) -> HttpResponse:
        response = cast(HttpResponse, super().dispatch(request, *args, **kwargs))
        return _private_account_response(response)


def staff_entry_url() -> str:
    origin = str(settings.PUBLIC_SITE_ORIGIN).rstrip("/")
    parsed = urlparse(origin)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValidationError(_("Configure the secure HTTPS public site origin first."))
    return f"{origin}{reverse('login')}"


def _staff_entry_manager(request: HttpRequest) -> BusinessMembership:
    tenant_request = cast(TenantRequest, request)
    membership = tenant_request.active_membership
    if (
        membership is None
        or not membership.is_active
        or not membership.business.is_active
        or not membership.can_manage_catalog
    ):
        raise PermissionDenied(_("Owner or manager permission is required."))
    return membership


@login_required
@require_safe
def staff_entry_qr(request: HttpRequest) -> HttpResponse:
    _staff_entry_manager(request)
    output = BytesIO()
    code = segno.make(staff_entry_url(), micro=False, error="m")
    code.save(
        output,
        kind="svg",
        scale=6,
        border=4,
        dark="#17365d",
        light="#ffffff",
        xmldecl=False,
    )
    response = HttpResponse(output.getvalue(), content_type="image/svg+xml")
    response["Cache-Control"] = "private, no-store"
    response["Content-Disposition"] = 'inline; filename="staff-browser-entry-qr.svg"'
    return response


@login_required
@require_safe
def staff_entry_poster(request: HttpRequest) -> HttpResponse:
    _staff_entry_manager(request)
    configuration_error: ValidationError | None
    try:
        login_url = staff_entry_url()
    except ValidationError as error:
        login_url = ""
        configuration_error = error
    else:
        configuration_error = None
    return render(
        request,
        "accounts/staff_entry_poster.html",
        {
            "login_url": login_url,
            "configuration_error": configuration_error,
        },
    )
