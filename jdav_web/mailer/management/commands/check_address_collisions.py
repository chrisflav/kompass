from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from mailer.addresses import collisions


class Command(BaseCommand):
    help = (
        "Reports forwarding addresses whose name is also the username of a login. "
        "Mail to such an address reaches only the forwarding address. Changes nothing."
    )
    requires_system_checks = []

    def handle(self, *args, **options):
        found = collisions()
        for address, user in found:
            self.stdout.write(
                "{}: forwarding address (id {}) and login {} (id {})".format(
                    address.email, address.pk, user.username, user.pk
                )
            )
        if found:
            raise CommandError(
                "{} collision(s) found. Rename the forwarding address or the login.".format(
                    len(found)
                )
            )
        self.stdout.write("No collisions between forwarding addresses and usernames.")
