"""``manage.py finance_upgrade_check`` — does this database settle as it did on 2.0?

Run against an installation's own data after ``migrate`` and before anybody
works on it, which in practice means on a restored copy of the production
database (see the deployment manual). Two checks:

* **Every statement that is not a draft** is settled twice: with the arithmetic
  of Kompass 2.0 (:mod:`finance.legacy_arithmetic`) and by the engine, which is
  what the statement's pages, documents and payouts read now. The allowance,
  the subsidies, the organisation fee, the LJP contribution and the total have
  to agree to the cent. A statement where they do not is printed with both
  figures.
* **Somebody can sign.** The reference ruleset asks for one signature from
  whoever holds ``finance.process_statementsubmitted``, and the rules name
  signers as *members*. With no member holding the permission — the treasurers
  are administrator accounts without a member record — no statement can be
  confirmed, where 2.0 confirmed it.

Any finding makes the command exit non-zero. It changes nothing.
"""

from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from finance.engine.context import permission_holders
from finance.legacy_arithmetic import compared_figures
from finance.models import Statement

#: The permission the reference ruleset's single approval step asks for.
SIGNING_PERMISSION = "finance.process_statementsubmitted"


class Command(BaseCommand):
    help = (
        "Compare every submitted and paid statement with the arithmetic of Kompass 2.0, "
        "and check that a member may confirm statements."
    )

    def handle(self, *args, **options):
        problems = []
        statements = Statement.objects.exclude(status=Statement.UNSUBMITTED).order_by("pk")
        for statement in statements:
            for figure, (before, after) in compared_figures(statement).items():
                if before != after:
                    problems.append(
                        f"statement {statement.pk} ({statement}, "
                        f"{statement.get_status_display()}): {figure} was {before} on 2.0, "
                        f"is {after} now"
                    )
        if not permission_holders([SIGNING_PERMISSION])[SIGNING_PERMISSION]:
            problems.append(
                f"no member holds {SIGNING_PERMISSION}, so nobody can confirm a statement: "
                "link a member to the treasurers' accounts, or give the permission to a "
                "member's account"
            )
        if problems:
            for problem in problems:
                self.stderr.write(f"  {problem}")
            raise CommandError(f"{len(problems)} finance problems; do not upgrade as it stands")
        self.stdout.write(
            self.style.SUCCESS(
                f"{statements.count()} submitted and paid statements settle as on 2.0, "
                "and a member may confirm them"
            )
        )
