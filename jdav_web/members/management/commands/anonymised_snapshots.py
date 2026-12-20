from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from members import anonymised


class Command(BaseCommand):
    help = (
        "Take the anonymised snapshots that are due and delete expired ones, as the daily task "
        "does; or revise the member tables of a quarter or the event tables of a year; or "
        "delete every snapshot."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--revise",
            nargs=2,
            metavar=("TABLES", "PERIOD"),
            help="'members 2026-Q3' (both member tables of a quarter, within 14 days after it) "
            "or 'events 2026' (every event table of a year)",
        )
        parser.add_argument(
            "--reason",
            default="",
            help="What kind of correction the revision makes (required; published, so no "
            "names, dates or numbers)",
        )
        parser.add_argument("--delete-all", action="store_true", help="Delete every snapshot")

    def handle(self, *args, **options):
        if options["delete_all"]:
            self.stdout.write(f"Deleted {anonymised.delete_all()} snapshots.")
            return
        try:
            if options["revise"]:
                tables, period = options["revise"]
                revise = {"members": anonymised.revise_members, "events": anonymised.revise_events}
                if tables not in revise:
                    raise CommandError("Revise 'members' or 'events'.")
                taken = revise[tables](period, options["reason"])
            else:
                taken = anonymised.take_snapshots()
        except anonymised.SnapshotError as error:
            raise CommandError(str(error))
        for snapshot in taken:
            self.stdout.write(
                f"Took {snapshot.table} {snapshot.period}, revision {snapshot.revision}."
            )
        if not taken:
            self.stdout.write("No snapshot was due.")
