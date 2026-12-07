"""Give a draft that 2.0 had rejected its numbers back.

``0016_import_reference_ruleset`` bound every statement to the first stored
version and let a statement's ``settings_snapshot`` win over the section's
numbers, so that a submitted or paid statement kept what it was submitted with.
Its docstring says exactly that — *submitted or paid* — but the code asked
nothing about the status, and one kind of draft carries a snapshot too: a
statement that 2.0 rejected. Rejecting set the status back to draft and left the
snapshot where it was, and 2.0 ignored it from then on, because it only read the
snapshot of a submitted statement. 0016 pinned such a draft to it instead: to
the numbers in force when it was first handed in, not the ones in force now.

This undoes that for exactly those drafts. A draft whose snapshot parameters
differ from the parameters of the version it is bound to was given them by
0016's overlay — a statement bound at creation copies the version's parameters
verbatim (``finance.engine.bind``) — so it gets the version's parameters, which
are the section's settings at the moment 0016 ran. On an upgrade from 2.0 that
is the same ``migrate``, so the draft settles with the numbers 2.0 would have
used for it today.

Nothing else is touched. The ``settings_snapshot`` stays as it is: nothing
reads it for a draft, and ``submit()`` captures a fresh one. A draft's
obligation rows are a cache that the next save rewrites, and a draft is
evaluated live in the meantime.

There is no reverse: the stale numbers were the mistake, and putting them back
would only make sense together with 0016's own reverse, which clears every
binding anyway.
"""

from django.db import migrations


def rebind_rejected_drafts(apps, _schema_editor):
    Statement = apps.get_model("finance", "Statement")
    drafts = Statement.objects.filter(status=0, ruleset__isnull=False).select_related("ruleset")
    for statement in drafts.iterator():
        if not statement.settings_snapshot:
            continue
        snapshot = dict(statement.ruleset_snapshot or {})
        version = statement.ruleset
        if snapshot.get("hash") != version.hash or snapshot.get("params") == version.params:
            continue
        snapshot["params"] = dict(version.params)
        statement.ruleset_snapshot = snapshot
        statement.save(update_fields=["ruleset_snapshot"])


class Migration(migrations.Migration):
    dependencies = [("finance", "0025_approval_constraint_override_withdrawn")]

    operations = [migrations.RunPython(rebind_rejected_drafts, migrations.RunPython.noop)]
