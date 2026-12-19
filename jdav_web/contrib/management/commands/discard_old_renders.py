"""``manage.py discard_old_renders`` — generated documents left behind in ``memberlists/``.

Every generated document is written to a render directory of its own (``new_render_dir`` in
``contrib/media.py``) and deleted once it is served or sent. Before that, documents were written
straight into ``memberlists/`` under the document's name and a date and never deleted, so an
installation that ran an older version still keeps every list, proof and export it ever
generated there, with the members' personal data. This deletes them: every file directly in
``memberlists/``, since nothing is written there any more.

It also deletes render directories older than ``--hours``. A render is served or sent within
seconds, so such a directory was left by a worker that was killed in the middle of one. Younger
ones are left alone: they may belong to a render running right now.

Run from the production entrypoint on every start, so that the old files go with the upgrade.
"""

import os
import shutil
import time

from contrib.media import media_dir
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = (
        "Delete documents left in the generated documents' directory by older versions, "
        "and render directories abandoned by an interrupted render."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--hours",
            type=float,
            default=24,
            help="Delete render directories older than this many hours (default: 24).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Only list what would be deleted.",
        )

    def handle(self, *args, hours, dry_run, verbosity, **options):
        if not os.path.isdir(media_dir()):
            return
        cutoff = time.time() - hours * 3600
        deleted = 0
        with os.scandir(media_dir()) as entries:
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        # Only render directories, and only abandoned ones.
                        if not entry.name.startswith("render-"):
                            continue
                        if entry.stat(follow_symlinks=False).st_mtime > cutoff:
                            continue
                        if not dry_run:
                            shutil.rmtree(entry.path, ignore_errors=True)
                    elif not dry_run:
                        os.remove(entry.path)
                except FileNotFoundError:
                    # Another master starting at the same time got there first; it counts it.
                    continue
                # A directory ``rmtree`` could not remove entirely is not counted as deleted.
                if not dry_run and os.path.lexists(entry.path):
                    continue
                # The names are those of the documents, members' names among them: not in
                # the container's log unless asked for.
                if dry_run or verbosity > 1:
                    self.stdout.write(entry.name)
                deleted += 1
        self.stdout.write(
            ("Would delete %d entries." if dry_run else "Deleted %d entries.") % deleted
        )
