import secrets
from typing import cast

from django import forms
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import SetPasswordForm
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from config.rate_limit import enforce_rate_limit

from .models import RecoveryCode, User
from .services import record_password_reset


class IssueForm(forms.Form):
    password = forms.CharField(label=_("Current password"), strip=False, widget=forms.PasswordInput)


class RedeemForm(forms.Form):
    email = forms.EmailField(label=_("Email"))
    code = forms.CharField(label=_("Recovery code"), widget=forms.PasswordInput, max_length=100)


def _digest(user: User, code: str) -> str:
    return salted_hmac(
        "ife.recovery", f"{user.pk}:{user.password}:{code}", algorithm="sha256"
    ).hexdigest()


@transaction.atomic
def issue(user: User, password: str) -> str | None:
    locked = User.objects.select_for_update().get(pk=user.pk, is_active=True)
    if not locked.check_password(password):
        return None
    value = secrets.token_urlsafe(24)
    RecoveryCode.objects.update_or_create(user=locked, defaults={"digest": _digest(locked, value)})
    return value


@never_cache
@sensitive_post_parameters()
@login_required
@require_http_methods(["GET", "POST"])
def generate(request: HttpRequest) -> HttpResponse:
    form = IssueForm(request.POST or None)
    value = None
    if request.method == "POST":
        blocked = enforce_rate_limit(request, scope="recovery-issue", limit=5, window_seconds=300)
        if blocked is not None:
            return blocked
        if form.is_valid():
            value = issue(cast(User, request.user), form.cleaned_data["password"])
            if value is None:
                form.add_error("password", _("Incorrect password."))
    return render(request, "accounts/recovery.html", {"form": form, "issue": True, "value": value})


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def redeem(request: HttpRequest) -> HttpResponse:
    form = RedeemForm(request.POST or None)
    passwords = SetPasswordForm(User(), request.POST or None)
    if request.method == "POST":
        blocked = enforce_rate_limit(request, scope="recovery-use", limit=8, window_seconds=600)
        if blocked is not None:
            return blocked
        if form.is_valid():
            with transaction.atomic():
                user = (
                    User.objects.select_for_update()
                    .filter(email__iexact=form.cleaned_data["email"], is_active=True)
                    .first()
                )
                entry = (
                    RecoveryCode.objects.select_for_update().filter(user=user).first()
                    if user
                    else None
                )
                if (
                    user
                    and entry
                    and constant_time_compare(
                        entry.digest, _digest(user, form.cleaned_data["code"])
                    )
                ):
                    passwords = SetPasswordForm(user, request.POST)
                    if passwords.is_valid():
                        passwords.save()
                        entry.delete()
                        record_password_reset(user=user)
                        return redirect("accounts:password-reset-complete")
                else:
                    form.add_error(None, _("Invalid or expired recovery code."))
    return render(request, "accounts/recovery.html", {"form": form, "passwords": passwords})
