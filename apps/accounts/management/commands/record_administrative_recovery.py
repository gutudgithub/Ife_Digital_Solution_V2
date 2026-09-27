from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.accounts.models import User
from apps.accounts.services import record_administrative_recovery
from apps.businesses.models import BusinessMembership


class Command(BaseCommand):
    help = "Record evidence after an approved administrator-led account recovery."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--actor-email", required=True)
        parser.add_argument("--target-email", required=True)
        parser.add_argument("--membership-id")
        parser.add_argument("--reason", required=True)
        parser.add_argument(
            "--outcome",
            choices=("completed", "refused", "failed"),
            required=True,
        )

    def handle(self, *args: object, **options: object) -> None:
        del args
        actor_email = str(options["actor_email"]).strip().casefold()
        target_email = str(options["target_email"]).strip().casefold()
        membership_value = str(options.get("membership_id") or "").strip()
        try:
            actor = User.objects.get(email=actor_email)
            target = User.objects.get(email=target_email)
        except User.DoesNotExist as error:
            raise CommandError("Actor and target users must already exist.") from error
        membership = None
        if membership_value:
            try:
                membership_id = UUID(membership_value)
            except ValueError as error:
                raise CommandError("membership-id must be a UUID.") from error
            try:
                membership = BusinessMembership.objects.get(pk=membership_id)
            except BusinessMembership.DoesNotExist as error:
                raise CommandError("Target membership does not exist.") from error
        try:
            event = record_administrative_recovery(
                actor=actor,
                target=target,
                membership=membership,
                reason=str(options["reason"]),
                outcome=str(options["outcome"]),
            )
        except PermissionDenied as error:
            raise CommandError(str(error)) from error
        except ValidationError as error:
            raise CommandError(error.messages[0]) from error
        self.stdout.write(
            self.style.SUCCESS(f"Administrative recovery evidence recorded as event {event.id}.")
        )
