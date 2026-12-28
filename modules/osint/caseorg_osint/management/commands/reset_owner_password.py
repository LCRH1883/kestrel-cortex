"""Recover the local account from the computer that runs OSINT. Reads the new password from stdin."""

import sys

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Set a new password for the OSINT account."

    def handle(self, *args, **options):
        users = list(get_user_model().objects.order_by("pk")[:2])
        if len(users) != 1:
            raise CommandError("There is no OSINT account yet. Open OSINT to create one." if not users
                               else "This workspace has more than one account.")
        user, password = users[0], sys.stdin.readline().rstrip("\r\n")
        try:
            validate_password(password, user=user)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        user.set_password(password)
        user.save(update_fields=["password"])
        self.stdout.write(f"Password changed. Sign in as {user.get_username()}.")
