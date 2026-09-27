from collections.abc import Mapping
from typing import cast

from django import forms
from django.contrib.auth.forms import (
    AdminUserCreationForm as DjangoAdminUserCreationForm,
)
from django.contrib.auth.forms import UserChangeForm as DjangoUserChangeForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import User
from apps.accounts.services import normalize_email
from apps.businesses.models import Branch, Business, MembershipRole


class AdminUserCreationForm(DjangoAdminUserCreationForm):
    class Meta:
        model = User
        fields = ("email", "full_name")


class UserChangeForm(DjangoUserChangeForm):
    class Meta:
        model = User
        fields = "__all__"


class MatchingPasswordForm(forms.Form):
    password1 = forms.CharField(
        label=_("Password"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label=_("Confirm password"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def password_user(self) -> User:
        return User(email="", full_name="")

    def clean(self) -> dict[str, object]:
        cleaned_data = super().clean() or {}
        password1 = cleaned_data.get("password1")
        password2 = cleaned_data.get("password2")
        if isinstance(password1, str) and isinstance(password2, str):
            if password1 != password2:
                self.add_error("password2", _("The two password fields did not match."))
            else:
                try:
                    validate_password(password1, user=self.password_user())
                except ValidationError as error:
                    self.add_error("password1", error)
        return cleaned_data


class OwnerRegistrationForm(MatchingPasswordForm):
    full_name = forms.CharField(label=_("Your full name"), max_length=150)
    email = forms.EmailField(
        label=_("Email address"),
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )
    business_name = forms.CharField(label=_("Business name"), max_length=160)
    branch_name = forms.CharField(label=_("First branch name"), max_length=120)
    terms_accepted = forms.BooleanField(
        label=_("I accept the operator terms and privacy notice."),
    )

    field_order = (
        "full_name",
        "email",
        "business_name",
        "branch_name",
        "password1",
        "password2",
        "terms_accepted",
    )

    def password_user(self) -> User:
        return User(
            email=normalize_email(str(self.data.get("email", ""))),
            full_name=str(self.data.get("full_name", "")).strip(),
        )

    def clean_email(self) -> str:
        return normalize_email(str(self.cleaned_data["email"]))


class StaffInvitationForm(forms.Form):
    full_name = forms.CharField(label=_("Staff full name"), max_length=150)
    email = forms.EmailField(label=_("Staff email address"))
    role = forms.ChoiceField(
        label=_("Role"),
        choices=(
            (MembershipRole.MANAGER, _("Manager")),
            (MembershipRole.CASHIER, _("Cashier")),
            (MembershipRole.STOCK_EMPLOYEE, _("Stock employee")),
        ),
    )
    assigned_branch = forms.ModelChoiceField(
        label=_("Assigned branch"),
        queryset=Branch.objects.none(),
        required=False,
    )
    owner_note = forms.CharField(
        label=_("Internal note"),
        max_length=240,
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text=_("Do not enter passwords or sensitive information."),
    )

    def __init__(
        self,
        data: Mapping[str, object] | None = None,
        *,
        business: Business,
    ) -> None:
        super().__init__(data=data)
        self.business = business
        branch_field = cast(forms.ModelChoiceField, self.fields["assigned_branch"])
        branch_field.queryset = Branch.objects.filter(
            business=business,
            is_active=True,
        )

    def clean_email(self) -> str:
        return normalize_email(str(self.cleaned_data["email"]))

    def clean(self) -> dict[str, object]:
        cleaned_data = super().clean() or {}
        role = cleaned_data.get("role")
        assigned_branch = cleaned_data.get("assigned_branch")
        if role in {MembershipRole.CASHIER, MembershipRole.STOCK_EMPLOYEE}:
            if not isinstance(assigned_branch, Branch):
                self.add_error("assigned_branch", _("This role requires an assigned branch."))
        if isinstance(assigned_branch, Branch) and assigned_branch.business_id != self.business.id:
            self.add_error(
                "assigned_branch",
                _("Select an active branch from this business."),
            )
        return cleaned_data


class StaffInvitationAcceptanceForm(MatchingPasswordForm):
    def __init__(
        self,
        data: Mapping[str, object] | None = None,
        *,
        invited_email: str,
        invited_full_name: str,
    ) -> None:
        super().__init__(data=data)
        self.invited_email = invited_email
        self.invited_full_name = invited_full_name

    def password_user(self) -> User:
        return User(email=self.invited_email, full_name=self.invited_full_name)


class StaffMembershipForm(forms.Form):
    role = forms.ChoiceField(
        label=_("Role"),
        choices=(
            (MembershipRole.MANAGER, _("Manager")),
            (MembershipRole.CASHIER, _("Cashier")),
            (MembershipRole.STOCK_EMPLOYEE, _("Stock employee")),
        ),
    )
    assigned_branch = forms.ModelChoiceField(
        label=_("Assigned branch"),
        queryset=Branch.objects.none(),
        required=False,
    )
    is_active = forms.BooleanField(label=_("Active access"), required=False)
    reason = forms.CharField(
        label=_("Reason for change"),
        max_length=240,
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(
        self,
        data: Mapping[str, object] | None = None,
        *,
        business: Business,
        initial: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(data=data, initial=dict(initial) if initial is not None else None)
        self.business = business
        branch_field = cast(forms.ModelChoiceField, self.fields["assigned_branch"])
        branch_field.queryset = Branch.objects.filter(
            business=business,
            is_active=True,
        )

    def clean(self) -> dict[str, object]:
        cleaned_data = super().clean() or {}
        role = cleaned_data.get("role")
        assigned_branch = cleaned_data.get("assigned_branch")
        if role in {MembershipRole.CASHIER, MembershipRole.STOCK_EMPLOYEE}:
            if not isinstance(assigned_branch, Branch):
                self.add_error("assigned_branch", _("This role requires an assigned branch."))
        if isinstance(assigned_branch, Branch) and assigned_branch.business_id != self.business.id:
            self.add_error(
                "assigned_branch",
                _("Select an active branch from this business."),
            )
        return cleaned_data
