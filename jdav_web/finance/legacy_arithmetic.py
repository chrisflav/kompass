"""The settlement arithmetic of Kompass 2.0, kept to compare against.

Up to 2.0 a statement's figures were about forty ``@property``\\ s on
``Statement``; since then they are what the section's ruleset resolves. This is
the old arithmetic, reproduced exactly as ``finance/models.py`` performed it in
v2.0.1 — ``float(settings.X)``, ``float(...)`` again on the way out of the
snapshot, ``0.9`` as a binary float, one ``cvt_to_decimal`` at the end — so that
there is something to say "unchanged" against:

* ``finance.tests.parity`` compares it with the engine over a spread of
  scenarios, and
* ``manage.py finance_upgrade_check`` compares it with the engine over the
  statements an installation actually has, before that installation goes live
  on a release with the engine.

Nothing here pays anything out. Do not "fix" it: a figure that differs from the
engine's is either a documented difference or a finding.
"""

from decimal import Decimal

from django.conf import settings
from members.models import Member
from utils import cvt_to_decimal

#: The aggregates the two are compared on, as ``(name, engine category)``. The
#: total has no category: the engine's is ``Statement.total``.
COMPARED_FIGURES = (
    ("total_allowance", "allowance"),
    ("total_subsidies", "subsidy"),
    ("total_org_fee", "org_fee"),
    ("paid_ljp_contributions", "ljp"),
    ("total", None),
)


def compared_figures(statement):
    """``{figure: (v2.0.1, engine)}`` for :data:`COMPARED_FIGURES`, both ``Decimal``."""
    result = statement.rule_result
    figures = {}
    for name, category in COMPARED_FIGURES:
        engine = statement.total if category is None else result.total_of(category)
        figures[name] = (Decimal(str(getattr(legacy, name)(statement))), Decimal(str(engine)))
    return figures


class legacy:
    """``models.py`` before this refactor, kept as the thing to agree with.

    Every method is the body of the property it is named after, at
    ``35cbf87`` (identical to v2.0.1 but for a ``help_text``), including its
    float round trips. It exists so that "unchanged" keeps meaning something
    once the properties themselves read transfers.
    """

    @staticmethod
    def get_setting(statement, key):
        if (
            statement.submitted
            and statement.settings_snapshot
            and key in statement.settings_snapshot
        ):
            return float(statement.settings_snapshot[key])
        return float(getattr(settings, key, 0))

    @staticmethod
    def euro_per_km(statement):
        if statement.excursion is None:
            return 0
        if statement.excursion.tour_approach in (0, 1):
            return legacy.get_setting(statement, "AID_PER_KM_TRAIN")
        return legacy.get_setting(statement, "AID_PER_KM_CAR")

    @staticmethod
    def transportation_per_yl(statement):
        if statement.excursion is None:
            return 0
        return cvt_to_decimal(
            statement.excursion.kilometers_traveled * legacy.euro_per_km(statement)
        )

    @staticmethod
    def allowance_per_yl(statement):
        if statement.excursion is None:
            return 0
        return cvt_to_decimal(
            statement.excursion.duration * legacy.get_setting(statement, "ALLOWANCE_PER_DAY")
        )

    @staticmethod
    def real_night_cost(statement):
        return min(statement.night_cost, Decimal(legacy.get_setting(statement, "MAX_NIGHT_COST")))

    @staticmethod
    def nights_per_yl(statement):
        if statement.excursion is None:
            return 0
        return statement.excursion.night_count * legacy.real_night_cost(statement)

    @staticmethod
    def real_staff_count(statement):
        if statement.excursion is None:
            return 0
        return min(statement.excursion.staff_count, statement.excursion.approved_staff_count)

    @staticmethod
    def total_allowance(statement):
        return legacy.allowance_per_yl(statement) * len(statement.allowance_to)

    @staticmethod
    def total_subsidies(statement):
        if statement.subsidy_to:
            return (
                legacy.transportation_per_yl(statement) + legacy.nights_per_yl(statement)
            ) * legacy.real_staff_count(statement)
        return cvt_to_decimal(0)

    @staticmethod
    def total_org_fee_theoretical(statement):
        if statement.excursion is None:
            return 0
        return cvt_to_decimal(
            legacy.get_setting(statement, "EXCURSION_ORG_FEE")
            * statement.excursion.duration
            * statement.excursion.old_participant_count
        )

    @staticmethod
    def total_org_fee(statement):
        if not statement.subsidy_to and not statement.allowance_to:
            return cvt_to_decimal(0)
        if hasattr(statement.excursion, "ljpproposal"):
            proposal = statement.excursion.ljpproposal
            if proposal.goal == proposal.LJP_QUALIFICATION:
                return cvt_to_decimal(0)
        return legacy.total_org_fee_theoretical(statement)

    @staticmethod
    def org_fee_payant(statement):
        if legacy.total_org_fee(statement) == 0:
            return None
        if statement.subsidy_to:
            return statement.subsidy_to
        return sorted(statement.allowance_to, key=lambda member: member.pk)[0]

    @staticmethod
    def total_staff(statement):
        return legacy.total_allowance(statement) + legacy.total_subsidies(statement)

    @staticmethod
    def total_bills(statement):
        return sum(bill.amount for bill in statement.bill_set.all() if bill.costs_covered)

    @staticmethod
    def total_bills_not_covered(statement):
        return sum(bill.amount for bill in statement.bill_set.all()) - legacy.total_bills(statement)

    @staticmethod
    def paid_ljp_contributions(statement):
        if hasattr(statement.excursion, "ljpproposal") and statement.ljp_to:
            if statement.excursion.theoretic_ljp_participant_count < 5:
                return 0
            not_covered = float(legacy.total_bills_not_covered(statement))
            return cvt_to_decimal(
                min(
                    (1 - legacy.get_setting(statement, "LJP_TAX"))
                    * legacy.get_setting(statement, "LJP_CONTRIBUTION_PER_DAY")
                    * statement.excursion.ljp_participant_count
                    * statement.excursion.ljp_duration,
                    (1 - legacy.get_setting(statement, "LJP_TAX"))
                    * 0.9
                    * (not_covered + float(legacy.total_staff(statement))),
                    not_covered,
                )
            )
        return 0

    @staticmethod
    def total(statement):
        return (
            legacy.total_bills(statement)
            + legacy.total_staff(statement)
            - legacy.total_org_fee(statement)
            + legacy.paid_ljp_contributions(statement)
        )

    @staticmethod
    def targets(statement):
        """``{member: amount}``, as ``transaction_issues`` derived it."""
        amounts: dict[Member, Decimal] = {}

        def add(member, amount):
            amounts[member] = amounts.get(member, Decimal(0)) + amount

        for bill in statement.bill_set.all():
            if bill.costs_covered and bill.paid_by:
                add(bill.paid_by, bill.amount)
        if statement.excursion is not None:
            for leader in statement.allowance_to:
                add(leader, legacy.allowance_per_yl(statement))
        if statement.subsidy_to:
            add(statement.subsidy_to, legacy.total_subsidies(statement))
        if legacy.total_org_fee(statement):
            add(legacy.org_fee_payant(statement), -legacy.total_org_fee(statement))
        if statement.ljp_to:
            add(statement.ljp_to, legacy.paid_ljp_contributions(statement))
        return amounts
