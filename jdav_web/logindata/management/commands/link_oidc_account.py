from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from logindata.models import OIDCAccount


class Command(BaseCommand):
    help = (
        "Links a user to the account with the given subject (sub claim) at the OpenID Connect "
        "provider, so that logging in there signs in as this user. With --unlink, removes the link."
    )

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("sub", nargs="?")
        parser.add_argument("--unlink", action="store_true")

    def handle(self, *args, **options):
        try:
            user = get_user_model().objects.get(username=options["username"])
        except get_user_model().DoesNotExist:
            raise CommandError(f"No user {options['username']}") from None
        if options["unlink"]:
            OIDCAccount.objects.filter(user=user).delete()
            self.stdout.write(f"{user.username} is not linked")
            return
        sub = options["sub"]
        if not sub:
            raise CommandError("Give the subject to link, or --unlink")
        if OIDCAccount.objects.filter(sub=sub).exclude(user=user).exists():
            raise CommandError(f"Subject {sub} is linked to another user")
        OIDCAccount.objects.update_or_create(user=user, defaults={"sub": sub})
        self.stdout.write(f"{user.username} is linked to {sub}")
