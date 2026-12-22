import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext as _

from apps.accounts.models import (
    AccessEventKind,
    AccessLifecycleEvent,
    OwnerRegistration,
    OwnerRegistrationStatus,
    StaffInvitation,
    StaffInvitationStatus,
    User,
)
from apps.businesses.models import (
    Branch,
    Business,
    BusinessMembership,
    BusinessType,
    MembershipRole,
)
from apps.public_profiles.services import public_origin


@dataclass(frozen=True)
class RegistrationSubmission:
    registration: OwnerRegistration | None
    raw_token: str
    existing_user: User | None = None


@dataclass(frozen=True)
class CompletedRegistration:
    user: User
    business: Business
    branch: Branch
    membership: BusinessMembership


@dataclass(frozen=True)
class InvitationSubmission:
    invitation: StaffInvitation
    raw_token: str


@dataclass(frozen=True)
class AcceptedInvitation:
    user: User
    membership: BusinessMembership


def normalize_email(email: str) -> str:
    return email.strip().casefold()


def email_digest(email: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode(),
        normalize_email(email).encode(),
        hashlib.sha256,
    ).hexdigest()


def _token_digest(raw_token: str, *, purpose: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode(),
        f"{purpose}:{raw_token}".encode(),
        hashlib.sha256,
    ).hexdigest()


def _new_token(*, purpose: str) -> tuple[str, str]:
    raw_token = secrets.token_urlsafe(32)
    return raw_token, _token_digest(raw_token, purpose=purpose)


def _token_matches(raw_token: str, *, purpose: str, stored_digest: str) -> bool:
    return hmac.compare_digest(
        _token_digest(raw_token, purpose=purpose),
        stored_digest,
    )


def owner_registration_preview(
    *,
    registration_id: UUID,
    raw_token: str,
) -> OwnerRegistration | None:
    registration = (
        OwnerRegistration.objects.select_related("user")
        .filter(pk=registration_id, status=OwnerRegistrationStatus.PENDING)
        .first()
    )
    if (
        registration is None
        or registration.expires_at <= timezone.now()
        or not _token_matches(
            raw_token,
            purpose="owner-registration",
            stored_digest=registration.token_digest,
        )
    ):
        return None
    return registration


def staff_invitation_preview(
    *,
    invitation_id: UUID,
    raw_token: str,
) -> StaffInvitation | None:
    invitation = (
        StaffInvitation.objects.select_related("business", "assigned_branch")
        .filter(pk=invitation_id, status=StaffInvitationStatus.PENDING)
        .first()
    )
    if (
        invitation is None
        or invitation.expires_at <= timezone.now()
        or not _token_matches(
            raw_token,
            purpose="staff-invitation",
            stored_digest=invitation.token_digest,
        )
    ):
        return None
    return invitation


def _absolute_url(path: str) -> str:
    return f"{public_origin()}{path}"


def _event(
    *,
    event_kind: str,
    business: Business | None = None,
    actor_user: User | None = None,
    actor_membership: BusinessMembership | None = None,
    target_user: User | None = None,
    target_membership: BusinessMembership | None = None,
    registration: OwnerRegistration | None = None,
    invitation: StaffInvitation | None = None,
    branch: Branch | None = None,
    target_email: str = "",
    outcome: str = "completed",
    previous_state: dict[str, object] | None = None,
    new_state: dict[str, object] | None = None,
    reason: str = "",
) -> AccessLifecycleEvent:
    return AccessLifecycleEvent.objects.create(
        business=business,
        event_kind=event_kind,
        actor_user=actor_user,
        actor_membership=actor_membership,
        target_user=target_user,
        target_membership=target_membership,
        registration=registration,
        invitation=invitation,
        branch=branch,
        target_email_digest=email_digest(target_email) if target_email else "",
        outcome=outcome,
        previous_state=previous_state or {},
        new_state=new_state or {},
        reason=reason,
    )


def _validate_password(password: str, *, user: User) -> None:
    validate_password(password, user=user)


@transaction.atomic
def submit_owner_registration(
    *,
    email: str,
    full_name: str,
    password: str,
    business_name: str,
    branch_name: str,
    terms_accepted: bool,
) -> RegistrationSubmission:
    if not settings.SELF_SERVICE_SIGNUP_ENABLED:
        raise PermissionDenied(_("Self-service registration is not currently available."))
    if not terms_accepted:
        raise ValidationError(_("You must accept the operator terms and privacy notice."))

    normalized_email = normalize_email(email)
    now = timezone.now()
    raw_token, token_digest = _new_token(purpose="owner-registration")
    user = User.objects.select_for_update().filter(email=normalized_email).first()
    if user is not None:
        if user.is_active or user.business_memberships.exists():
            return RegistrationSubmission(registration=None, raw_token="", existing_user=user)
        try:
            registration = OwnerRegistration.objects.select_for_update().get(user=user)
        except OwnerRegistration.DoesNotExist:
            return RegistrationSubmission(registration=None, raw_token="")
        _validate_password(password, user=user)
        user.full_name = full_name.strip()
        user.set_password(password)
        user.save(update_fields=("full_name", "password"))
        registration.requested_business_name = business_name.strip()
        registration.requested_branch_name = branch_name.strip()
        registration.terms_version = settings.OPERATOR_TERMS_VERSION
        registration.privacy_version = settings.OPERATOR_PRIVACY_VERSION
        registration.accepted_at = now
        registration.token_digest = token_digest
        registration.expires_at = now + timedelta(hours=settings.OWNER_REGISTRATION_EXPIRY_HOURS)
        registration.consumed_at = None
        registration.invalidated_at = None
        registration.status = OwnerRegistrationStatus.PENDING
        registration.save()
        _event(
            event_kind=AccessEventKind.OWNER_VERIFICATION_RESENT,
            target_user=user,
            registration=registration,
            target_email=normalized_email,
            new_state={"status": OwnerRegistrationStatus.PENDING},
        )
        return RegistrationSubmission(registration=registration, raw_token=raw_token)

    user = User(
        email=normalized_email,
        full_name=full_name.strip(),
        is_active=False,
    )
    _validate_password(password, user=user)
    user.set_password(password)
    try:
        with transaction.atomic():
            user.save()
    except IntegrityError:
        return RegistrationSubmission(registration=None, raw_token="")
    registration = OwnerRegistration.objects.create(
        user=user,
        requested_business_name=business_name.strip(),
        requested_branch_name=branch_name.strip(),
        terms_version=settings.OPERATOR_TERMS_VERSION,
        privacy_version=settings.OPERATOR_PRIVACY_VERSION,
        accepted_at=now,
        token_digest=token_digest,
        expires_at=now + timedelta(hours=settings.OWNER_REGISTRATION_EXPIRY_HOURS),
    )
    _event(
        event_kind=AccessEventKind.OWNER_REGISTRATION_SUBMITTED,
        target_user=user,
        registration=registration,
        target_email=normalized_email,
        new_state={"status": OwnerRegistrationStatus.PENDING},
    )
    return RegistrationSubmission(registration=registration, raw_token=raw_token)


def send_owner_verification_email(
    *,
    registration: OwnerRegistration,
    raw_token: str,
) -> None:
    verification_url = _absolute_url(
        reverse(
            "accounts:verify-owner-registration",
            args=(registration.id, raw_token),
        )
    )
    send_mail(
        subject=_("Verify your Ife business owner account"),
        message=_(
            "Verify your email and create your business by opening this link:\n%(url)s\n\n"
            "If you did not request this account, ignore this email."
        )
        % {"url": verification_url},
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[registration.user.email],
        fail_silently=False,
    )


def send_existing_account_email(*, user: User) -> None:
    send_mail(
        subject=_("You already have an Ife account"),
        message=_(
            "Someone, possibly you, tried to create a new Ife business account with this "
            "email address. This email already has an Ife account, so no new account was "
            "created.\n\nSign in: %(login_url)s\nForgot your password? %(reset_url)s\n\n"
            "If this was not you, you can ignore this email. Your account has not changed."
        )
        % {
            "login_url": _absolute_url(reverse("login")),
            "reset_url": _absolute_url(reverse("accounts:password-reset")),
        },
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )


def complete_owner_registration(
    *,
    registration_id: UUID,
    raw_token: str,
) -> CompletedRegistration:
    completed: CompletedRegistration | None = None
    rejected_after_commit = False
    with transaction.atomic():
        registration = (
            OwnerRegistration.objects.select_for_update()
            .select_related("user")
            .get(pk=registration_id)
        )
        user = registration.user
        if not _token_matches(
            raw_token,
            purpose="owner-registration",
            stored_digest=registration.token_digest,
        ):
            raise ValidationError(_("This verification link is no longer valid."))
        if registration.status != OwnerRegistrationStatus.PENDING:
            raise ValidationError(_("This verification link is no longer valid."))
        if registration.expires_at <= timezone.now():
            registration.status = OwnerRegistrationStatus.EXPIRED
            registration.invalidated_at = timezone.now()
            registration.save(update_fields=("status", "invalidated_at", "updated_at"))
            _event(
                event_kind=AccessEventKind.OWNER_REGISTRATION_EXPIRED,
                target_user=user,
                registration=registration,
                target_email=user.email,
                outcome="expired",
            )
            rejected_after_commit = True
        elif user.is_active or user.business_memberships.exists():
            registration.status = OwnerRegistrationStatus.INVALIDATED
            registration.invalidated_at = timezone.now()
            registration.save(update_fields=("status", "invalidated_at", "updated_at"))
            _event(
                event_kind=AccessEventKind.OWNER_REGISTRATION_INVALIDATED,
                target_user=user,
                registration=registration,
                target_email=user.email,
                outcome="invalidated",
                reason="authority_already_exists",
            )
            rejected_after_commit = True
        else:
            slug_base = slugify(registration.requested_business_name) or "business"
            slug = f"{slug_base[:147]}-{registration.id.hex}"
            branch_code = slugify(registration.requested_branch_name)[:40] or "main"
            business = Business.objects.create(
                name=registration.requested_business_name,
                slug=slug,
                business_type=BusinessType.CLOTHING_FOOTWEAR,
            )
            branch = Branch.objects.create(
                business=business,
                name=registration.requested_branch_name,
                code=branch_code,
            )
            membership = BusinessMembership.objects.create(
                business=business,
                user=user,
                assigned_branch=branch,
                role=MembershipRole.OWNER,
            )
            user.is_active = True
            user.save(update_fields=("is_active",))
            registration.status = OwnerRegistrationStatus.COMPLETED
            registration.consumed_at = timezone.now()
            registration.save(update_fields=("status", "consumed_at", "updated_at"))
            _event(
                event_kind=AccessEventKind.OWNER_REGISTRATION_COMPLETED,
                business=business,
                target_user=user,
                target_membership=membership,
                registration=registration,
                branch=branch,
                target_email=user.email,
                new_state={
                    "business_id": str(business.id),
                    "branch_id": str(branch.id),
                    "membership_id": str(membership.id),
                    "role": MembershipRole.OWNER,
                },
            )
            completed = CompletedRegistration(
                user=user,
                business=business,
                branch=branch,
                membership=membership,
            )
    if rejected_after_commit:
        raise ValidationError(_("This verification link is no longer valid."))
    if completed is None:
        raise ValidationError(_("This verification link is no longer valid."))
    return completed


def _locked_owner(membership: BusinessMembership) -> BusinessMembership:
    owner = (
        BusinessMembership.objects.select_for_update()
        .select_related("business", "user")
        .filter(
            pk=membership.pk,
            business=membership.business,
            user=membership.user,
            is_active=True,
            role=MembershipRole.OWNER,
            business__is_active=True,
            user__is_active=True,
        )
        .first()
    )
    if owner is None:
        raise PermissionDenied(_("Owner permission is required."))
    return owner


def _validate_invitation_branch(
    *,
    owner: BusinessMembership,
    intended_role: str,
    assigned_branch: Branch | None,
) -> None:
    if intended_role not in {
        MembershipRole.MANAGER,
        MembershipRole.CASHIER,
        MembershipRole.STOCK_EMPLOYEE,
    }:
        raise ValidationError(_("The selected staff role is not available."))
    if intended_role in {MembershipRole.CASHIER, MembershipRole.STOCK_EMPLOYEE}:
        if assigned_branch is None:
            raise ValidationError(_("This role requires an assigned branch."))
    if assigned_branch is not None and (
        assigned_branch.business_id != owner.business_id or not assigned_branch.is_active
    ):
        raise ValidationError(_("Select an active branch from this business."))


@transaction.atomic
def create_staff_invitation(
    *,
    actor: BusinessMembership,
    email: str,
    full_name: str,
    intended_role: str,
    assigned_branch: Branch | None,
    owner_note: str,
) -> InvitationSubmission:
    owner = _locked_owner(actor)
    _validate_invitation_branch(
        owner=owner,
        intended_role=intended_role,
        assigned_branch=assigned_branch,
    )
    normalized_email = normalize_email(email)
    if User.objects.filter(email=normalized_email).exists():
        raise ValidationError({"email": _("This email cannot be invited through self-service.")})
    if StaffInvitation.objects.filter(
        business=owner.business,
        email=normalized_email,
        status=StaffInvitationStatus.PENDING,
    ).exists():
        raise ValidationError({"email": _("A pending invitation already exists for this email.")})
    raw_token, token_digest = _new_token(purpose="staff-invitation")
    invitation = StaffInvitation(
        business=owner.business,
        email=normalized_email,
        intended_full_name=full_name.strip(),
        intended_role=intended_role,
        assigned_branch=assigned_branch,
        invited_by=owner,
        token_digest=token_digest,
        expires_at=timezone.now() + timedelta(hours=settings.STAFF_INVITATION_EXPIRY_HOURS),
        owner_note=owner_note.strip(),
    )
    try:
        with transaction.atomic():
            invitation.full_clean()
            invitation.save()
    except IntegrityError as error:
        raise ValidationError(
            {"email": _("A pending invitation already exists for this email.")}
        ) from error
    _event(
        event_kind=AccessEventKind.INVITATION_CREATED,
        business=owner.business,
        actor_user=owner.user,
        actor_membership=owner,
        invitation=invitation,
        branch=assigned_branch,
        target_email=normalized_email,
        new_state={
            "role": intended_role,
            "branch_id": str(assigned_branch.id) if assigned_branch else None,
            "status": StaffInvitationStatus.PENDING,
        },
    )
    return InvitationSubmission(invitation=invitation, raw_token=raw_token)


def send_staff_invitation_email(
    *,
    invitation: StaffInvitation,
    raw_token: str,
) -> None:
    acceptance_url = _absolute_url(
        reverse(
            "accounts:accept-staff-invitation",
            args=(invitation.id, raw_token),
        )
    )
    send_mail(
        subject=_("You are invited to join %(business)s on Ife")
        % {"business": invitation.business.name},
        message=_(
            "%(owner)s invited you to join %(business)s as %(role)s. "
            "Choose your password by opening this link:\n%(url)s\n\n"
            "If you do not recognize this invitation, ignore this email."
        )
        % {
            "owner": invitation.invited_by.user.full_name,
            "business": invitation.business.name,
            "role": invitation.get_intended_role_display(),
            "url": acceptance_url,
        },
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[invitation.email],
        fail_silently=False,
    )


def _locked_owner_invitation(
    *,
    actor: BusinessMembership,
    invitation_id: UUID,
) -> tuple[BusinessMembership, StaffInvitation]:
    owner = _locked_owner(actor)
    invitation = (
        StaffInvitation.objects.select_for_update()
        .select_related("business", "invited_by__user")
        .filter(pk=invitation_id, business=owner.business)
        .first()
    )
    if invitation is None:
        raise ValidationError(_("The invitation is unavailable."))
    return owner, invitation


@transaction.atomic
def resend_staff_invitation(
    *,
    actor: BusinessMembership,
    invitation_id: UUID,
) -> InvitationSubmission:
    owner, invitation = _locked_owner_invitation(
        actor=actor,
        invitation_id=invitation_id,
    )
    if invitation.status not in {
        StaffInvitationStatus.PENDING,
        StaffInvitationStatus.EXPIRED,
    }:
        raise ValidationError(_("This invitation cannot be resent."))
    if User.objects.filter(email=invitation.email).exists():
        raise ValidationError(_("This invitation cannot be resent."))
    raw_token, token_digest = _new_token(purpose="staff-invitation")
    invitation.token_digest = token_digest
    invitation.expires_at = timezone.now() + timedelta(hours=settings.STAFF_INVITATION_EXPIRY_HOURS)
    invitation.status = StaffInvitationStatus.PENDING
    invitation.revoked_at = None
    invitation.invalidated_at = None
    invitation.save(
        update_fields=(
            "token_digest",
            "expires_at",
            "status",
            "revoked_at",
            "invalidated_at",
            "updated_at",
        )
    )
    _event(
        event_kind=AccessEventKind.INVITATION_RESENT,
        business=owner.business,
        actor_user=owner.user,
        actor_membership=owner,
        invitation=invitation,
        branch=invitation.assigned_branch,
        target_email=invitation.email,
        new_state={"status": StaffInvitationStatus.PENDING},
    )
    return InvitationSubmission(invitation=invitation, raw_token=raw_token)


@transaction.atomic
def revoke_staff_invitation(
    *,
    actor: BusinessMembership,
    invitation_id: UUID,
) -> StaffInvitation:
    owner, invitation = _locked_owner_invitation(
        actor=actor,
        invitation_id=invitation_id,
    )
    if invitation.status != StaffInvitationStatus.PENDING:
        raise ValidationError(_("This invitation cannot be revoked."))
    invitation.status = StaffInvitationStatus.REVOKED
    invitation.revoked_at = timezone.now()
    invitation.save(update_fields=("status", "revoked_at", "updated_at"))
    _event(
        event_kind=AccessEventKind.INVITATION_REVOKED,
        business=owner.business,
        actor_user=owner.user,
        actor_membership=owner,
        invitation=invitation,
        branch=invitation.assigned_branch,
        target_email=invitation.email,
        new_state={"status": StaffInvitationStatus.REVOKED},
    )
    return invitation


def accept_staff_invitation(
    *,
    invitation_id: UUID,
    raw_token: str,
    password: str,
) -> AcceptedInvitation:
    accepted: AcceptedInvitation | None = None
    rejected_after_commit = False
    with transaction.atomic():
        invitation = (
            StaffInvitation.objects.select_for_update()
            .select_related("business")
            .get(pk=invitation_id)
        )
        if not _token_matches(
            raw_token,
            purpose="staff-invitation",
            stored_digest=invitation.token_digest,
        ):
            raise ValidationError(_("This invitation is no longer valid."))
        if invitation.status != StaffInvitationStatus.PENDING:
            raise ValidationError(_("This invitation is no longer valid."))
        if invitation.expires_at <= timezone.now():
            invitation.status = StaffInvitationStatus.EXPIRED
            invitation.invalidated_at = timezone.now()
            invitation.save(update_fields=("status", "invalidated_at", "updated_at"))
            _event(
                event_kind=AccessEventKind.INVITATION_EXPIRED,
                business=invitation.business,
                invitation=invitation,
                branch=invitation.assigned_branch,
                target_email=invitation.email,
                outcome="expired",
            )
            rejected_after_commit = True
        elif not invitation.business.is_active:
            invitation.status = StaffInvitationStatus.INVALIDATED
            invitation.invalidated_at = timezone.now()
            invitation.save(update_fields=("status", "invalidated_at", "updated_at"))
            _event(
                event_kind=AccessEventKind.INVITATION_INVALIDATED,
                business=invitation.business,
                invitation=invitation,
                branch=invitation.assigned_branch,
                target_email=invitation.email,
                outcome="invalidated",
                reason="business_inactive",
            )
            rejected_after_commit = True
        elif invitation.assigned_branch is not None and not invitation.assigned_branch.is_active:
            invitation.status = StaffInvitationStatus.INVALIDATED
            invitation.invalidated_at = timezone.now()
            invitation.save(update_fields=("status", "invalidated_at", "updated_at"))
            _event(
                event_kind=AccessEventKind.INVITATION_INVALIDATED,
                business=invitation.business,
                invitation=invitation,
                branch=invitation.assigned_branch,
                target_email=invitation.email,
                outcome="invalidated",
                reason="branch_inactive",
            )
            rejected_after_commit = True
        elif User.objects.filter(email=invitation.email).exists():
            invitation.status = StaffInvitationStatus.INVALIDATED
            invitation.invalidated_at = timezone.now()
            invitation.save(update_fields=("status", "invalidated_at", "updated_at"))
            _event(
                event_kind=AccessEventKind.INVITATION_INVALIDATED,
                business=invitation.business,
                invitation=invitation,
                branch=invitation.assigned_branch,
                target_email=invitation.email,
                outcome="invalidated",
                reason="user_already_exists",
            )
            rejected_after_commit = True
        else:
            user = User(
                email=invitation.email,
                full_name=invitation.intended_full_name,
                is_active=True,
            )
            _validate_password(password, user=user)
            user.set_password(password)
            try:
                with transaction.atomic():
                    user.save()
                    membership = BusinessMembership.objects.create(
                        business=invitation.business,
                        user=user,
                        assigned_branch=invitation.assigned_branch,
                        role=invitation.intended_role,
                    )
            except IntegrityError:
                invitation.status = StaffInvitationStatus.INVALIDATED
                invitation.invalidated_at = timezone.now()
                invitation.save(update_fields=("status", "invalidated_at", "updated_at"))
                _event(
                    event_kind=AccessEventKind.INVITATION_INVALIDATED,
                    business=invitation.business,
                    invitation=invitation,
                    branch=invitation.assigned_branch,
                    target_email=invitation.email,
                    outcome="invalidated",
                    reason="concurrent_account_conflict",
                )
                rejected_after_commit = True
            else:
                invitation.status = StaffInvitationStatus.ACCEPTED
                invitation.accepted_user = user
                invitation.created_membership = membership
                invitation.consumed_at = timezone.now()
                invitation.save(
                    update_fields=(
                        "status",
                        "accepted_user",
                        "created_membership",
                        "consumed_at",
                        "updated_at",
                    )
                )
                _event(
                    event_kind=AccessEventKind.INVITATION_ACCEPTED,
                    business=invitation.business,
                    target_user=user,
                    target_membership=membership,
                    invitation=invitation,
                    branch=invitation.assigned_branch,
                    target_email=invitation.email,
                    new_state={
                        "role": membership.role,
                        "branch_id": str(membership.assigned_branch_id)
                        if membership.assigned_branch_id
                        else None,
                        "active": membership.is_active,
                    },
                )
                accepted = AcceptedInvitation(user=user, membership=membership)
    if rejected_after_commit or accepted is None:
        raise ValidationError(_("This invitation is no longer valid."))
    return accepted


@transaction.atomic
def update_staff_membership(
    *,
    actor: BusinessMembership,
    membership_id: UUID,
    role: str,
    assigned_branch: Branch | None,
    is_active: bool,
    reason: str,
) -> BusinessMembership:
    owner = _locked_owner(actor)
    membership = (
        BusinessMembership.objects.select_for_update()
        .select_related("user")
        .filter(pk=membership_id, business=owner.business)
        .first()
    )
    if membership is None or membership.role == MembershipRole.OWNER:
        raise ValidationError(_("This staff membership cannot be changed."))
    _validate_invitation_branch(
        owner=owner,
        intended_role=role,
        assigned_branch=assigned_branch,
    )
    previous_role = membership.role
    previous_branch_id = membership.assigned_branch_id
    previous_active = membership.is_active
    membership.role = role
    membership.assigned_branch = assigned_branch
    membership.is_active = is_active
    membership.save()

    if previous_role != membership.role:
        _event(
            event_kind=AccessEventKind.MEMBERSHIP_ROLE_CHANGED,
            business=owner.business,
            actor_user=owner.user,
            actor_membership=owner,
            target_user=membership.user,
            target_membership=membership,
            branch=assigned_branch,
            previous_state={"role": previous_role},
            new_state={"role": membership.role},
            reason=reason.strip(),
        )
    if previous_branch_id != membership.assigned_branch_id:
        _event(
            event_kind=AccessEventKind.MEMBERSHIP_BRANCH_CHANGED,
            business=owner.business,
            actor_user=owner.user,
            actor_membership=owner,
            target_user=membership.user,
            target_membership=membership,
            branch=assigned_branch,
            previous_state={"branch_id": str(previous_branch_id) if previous_branch_id else None},
            new_state={
                "branch_id": str(membership.assigned_branch_id)
                if membership.assigned_branch_id
                else None
            },
            reason=reason.strip(),
        )
    if previous_active != membership.is_active:
        _event(
            event_kind=(
                AccessEventKind.MEMBERSHIP_ACTIVATED
                if membership.is_active
                else AccessEventKind.MEMBERSHIP_DEACTIVATED
            ),
            business=owner.business,
            actor_user=owner.user,
            actor_membership=owner,
            target_user=membership.user,
            target_membership=membership,
            branch=assigned_branch,
            previous_state={"active": previous_active},
            new_state={"active": membership.is_active},
            reason=reason.strip(),
        )
    return membership


def record_password_reset(*, user: User) -> AccessLifecycleEvent:
    membership = (
        user.business_memberships.select_related("business")
        .filter(is_active=True, business__is_active=True)
        .first()
    )
    return _event(
        event_kind=AccessEventKind.PASSWORD_RESET_COMPLETED,
        business=membership.business if membership else None,
        target_user=user,
        target_membership=membership,
        target_email=user.email,
    )


@transaction.atomic
def record_administrative_recovery(
    *,
    actor: User,
    target: User,
    membership: BusinessMembership | None,
    reason: str,
    outcome: str,
) -> AccessLifecycleEvent:
    if not actor.is_active or not actor.is_staff:
        raise PermissionDenied(_("Platform administrator permission is required."))
    safe_reason = reason.strip()
    safe_outcome = outcome.strip()
    if not safe_reason or len(safe_reason) > 240:
        raise ValidationError(_("Provide a safe recovery reason of at most 240 characters."))
    if safe_outcome not in {"completed", "refused", "failed"}:
        raise ValidationError(_("Choose a valid administrative recovery outcome."))
    if membership is not None and membership.user_id != target.id:
        raise ValidationError(_("The target membership must belong to the target user."))
    return _event(
        event_kind=AccessEventKind.ADMINISTRATIVE_RECOVERY,
        business=membership.business if membership is not None else None,
        actor_user=actor,
        target_user=target,
        target_membership=membership,
        branch=membership.assigned_branch if membership is not None else None,
        target_email=target.email,
        outcome=safe_outcome,
        reason=safe_reason,
    )
