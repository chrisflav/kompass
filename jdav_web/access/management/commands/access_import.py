from access import importer
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError


class Command(BaseCommand):
    help = (
        "Imports today's permission groups, per-user permissions, member access lists, "
        "Kompass access and finance roles into roles, after comparing every account's rights "
        "before and after. Refuses, writing nothing, if an account would lose a right or an "
        "unknown codename is granted. With --dry-run, prints the comparison only. Names "
        "accounts by id only, unless --names."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true", help="Print the comparison, change nothing."
        )
        parser.add_argument(
            "--names", action="store_true", help="Show usernames next to account ids."
        )

    def handle(self, *args, **options):
        try:
            comparison = importer.run(dry_run=options["dry_run"])
        except importer.ImportRefused as refused:
            self.stdout.write(refused.comparison.text(names=options["names"]))
            raise CommandError("Nothing was imported: rights would be lost.") from None
        self.stdout.write(comparison.text(names=options["names"]))
        if options["dry_run"] and comparison.refused:
            raise CommandError("The import would refuse: rights would be lost.")
