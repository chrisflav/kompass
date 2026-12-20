"""Signatures are withdrawn, not deleted, when a statement goes back a stage.

``Approval.withdrawn_at`` records when; a withdrawn signature no longer counts
but stays as the record of who signed the earlier version. ``current`` is
``True`` while a signature counts and ``NULL`` once withdrawn, and joins the
two "once per signer" constraints, so that a withdrawn signature does not stop
its signer from signing again (a ``NULL`` never collides in a unique index; a
condition on the constraint is no option, MariaDB drops it).

The new constraints are added before the old ones are removed: on MySQL and
MariaDB a unique index that starts with ``statement_id`` can serve the
foreign key, and one always does.
"""

from django.conf import settings
from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0031_schedule_statement_reminders"),
        ("members", "0070_newmemberonlist_member_index"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="approval",
            name="current",
            field=models.BooleanField(default=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name="approval",
            name="withdrawn_at",
            field=models.DateTimeField(
                blank=True,
                default=None,
                help_text="Set when the statement went back a stage. The signature no longer counts, and is kept as a record of who signed the earlier version.",
                null=True,
                verbose_name="Withdrawn on",
            ),
        ),
        migrations.AddConstraint(
            model_name="approval",
            constraint=models.UniqueConstraint(
                fields=("statement", "member", "current"),
                name="finance_approval_current_once_per_member",
            ),
        ),
        migrations.AddConstraint(
            model_name="approval",
            constraint=models.UniqueConstraint(
                fields=("statement", "user", "current"),
                name="finance_approval_current_once_per_account",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="approval",
            name="finance_approval_once_per_member",
        ),
        migrations.RemoveConstraint(
            model_name="approval",
            name="finance_approval_once_per_account",
        ),
    ]
