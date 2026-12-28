"""Turn off two-step sign-in for an account whose owner lost both the phone and the recovery codes.

    python manage.py turn_off_two_step USERNAME          asks first
    python manage.py turn_off_two_step USERNAME --yes    does not ask

Needs access to the server itself. The password stays as it is, and is then enough to sign in: set two-step sign-in up
again in Settings → Account. The activity log records that it was turned off here.
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from caseorg_core.platform import session_limits, two_step


class Command(BaseCommand):
    help = "Turn off two-step sign-in for an account that lost its authenticator app and recovery codes."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--yes", action="store_true", help="Do not ask first")

    def handle(self, *args, username, yes, **options):
        user = get_user_model().objects.filter(username=username).first()
        if user is None:
            raise CommandError(f"There is no account named {username!r}.")
        if not two_step.state(user)["on"]:
            self.stdout.write(f"Two-step sign-in is already off for {username}.")
            return
        if not yes and input(f"Turn off two-step sign-in for {username}? The password alone will then be enough. "
                             "Type yes: ").strip().lower() != "yes":
            raise CommandError("Nothing was changed.")
        two_step.turn_off(user, by="server command")
        session_limits.end_others(user)
        self.stdout.write(f"Two-step sign-in is off for {username}. Set it up again in Settings, under Account. "
                          "Every browser that was signed in to the account must sign in again.")
