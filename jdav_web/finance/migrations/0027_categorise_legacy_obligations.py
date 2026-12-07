"""Give the obligations of statements paid out before ``0016`` their categories.

``0016`` wrote down a statement that was already paid out as the transactions
it was paid with: one row per transaction, ``category="legacy"``. That keeps
the money exact, but every figure a document reads by category — the
allowance, the subsidy, the organisation fee, the LJP contribution, and what is
derived from them (``total_staff``, ``total_theoretic``) — then reads 0.00 for
every trip paid out under 2.0, and a re-printed summary lists the covered
bills twice, once as receipts and once as unexplained payout lines.

This migration splits those rows into the categories the 2.0 code computed
them from. The split is recomputed with the 2.0 arithmetic itself, copied
below — floats where it used floats, rounding where it rounded — against the
numbers the statement was submitted with (its snapshot parameters) and its
stored answers. It is then **reconciled with the stored transactions**: per
member, the split has to add up to the cent to what was actually paid. Only
then are the ``legacy`` rows superseded (kept, as a frozen record is, not
deleted) and the categorised rows written beside them, frozen at the same
moment. A statement that does not reconcile — the trip was edited after the
payout, a transaction was booked by hand — keeps its ``legacy`` rows
untouched, and the migration says which one and why. Nothing is ever written
that disagrees with the money that left the account.

The check is per member, and that is all the transactions can say. 2.0 booked
one transaction per member it owed (``transaction_issues``) and none for a
covered bill without a payer: that money was paid out of the section's till,
not transferred, so there is no record of it to reconcile with. Those bills
come from the ``Bill`` rows as they are, and they are the only rows not
addressed to a member. The section's net payout is therefore the transaction
total plus the payerless covered bills, *exactly*, once the per-member check
has passed: comparing it with the transaction total as well could not fail.
It is also why the balance row of such a statement is larger than the one
``0016`` wrote: 2.0's ``total`` counted those bills too.

A statement whose recomputed split is empty — nothing covered, nothing claimed,
only zero transactions — keeps its ``legacy`` rows as well. There is nothing
to categorise, and a statement left with only a balance row would no longer be
recognisably legacy to ``engine.statements.verify``, which would then replay
today's rules against it.

A participant without a birth date counts as age 0, as ``_age`` returns it:
not old enough to pay the organisation fee, and too young for the LJP age
band. 2.0 could not compute such a statement at all (``Member.age`` failed), so
whatever it paid was booked by other means; if the figures do not match, the
reconciliation catches it like any other mismatch.

Why a migration and not a fallback on the read path: a paid statement is
read, on ``main``, from what was written down and never re-evaluated. A
fallback would re-run the 2.0 arithmetic against today's excursion on every
read, which is exactly the drift freezing exists to stop, and it could not
check itself against the transactions. Done once here, the figures are checked
against the money before they are kept, and from then on these statements
read like any other paid one.

The rows keep ``rule_id="legacy"``: they were not produced by the rules, so
``engine.statements.verify`` must keep skipping them rather than replay
today's ruleset against a payout made under 2.0.

The organisation fee counts participants of 27 or older on the day the
statement was paid out (today, if that is not recorded). 2.0 counted them on
the day it was asked, so its figure for an old trip crept upwards as
participants had birthdays; the payout day is the one the transactions were
checked against.

Everything is a copy rather than an import, for the reason ``0016`` gives.
``finance.legacy_arithmetic`` is the same arithmetic on today's models; the
tests compare the two.
"""

import logging
import math
from collections import defaultdict
from datetime import UTC
from decimal import Decimal
from decimal import ROUND_HALF_DOWN

from dateutil.relativedelta import relativedelta
from django.db import migrations
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

LEGACY = "legacy"
CONFIRMED = 2
#: ``MUSKELKRAFT_ANREISE`` and ``OEFFENTLICHE_ANREISE``: the train rate.
TRAIN_RATE_APPROACHES = (0, 1)
#: ``LJPProposal.LJP_QUALIFICATION``.
LJP_QUALIFICATION = 1
ORG_FEE_AGE = 27


def _money(value):
    """``utils.cvt_to_decimal``."""
    return Decimal(value).quantize(Decimal(".01"), rounding=ROUND_HALF_DOWN)


def _cents(amount):
    return int(_money(amount) * 100)


def _age(birth_date, on):
    return relativedelta(on, birth_date).years if birth_date else None


class _Trip:
    """The excursion properties the 2.0 statement read, on historical models."""

    def __init__(self, apps, excursion):
        NewMemberOnList = apps.get_model("members", "NewMemberOnList")
        LJPProposal = apps.get_model("members", "LJPProposal")
        Intervention = apps.get_model("members", "Intervention")
        self.excursion = excursion
        self.leaders = set(excursion.jugendleiter.all())
        self.on_list = {
            entry.member
            for entry in NewMemberOnList.objects.filter(
                content_type__app_label="members",
                content_type__model="freizeit",
                object_id=excursion.pk,
            ).select_related("member")
        }
        self.participants = self.on_list - self.leaders
        self.proposal = LJPProposal.objects.filter(excursion_id=excursion.pk).first()
        self.interventions = list(Intervention.objects.filter(ljp_proposal=self.proposal))

    @property
    def night_count(self):
        return (self.excursion.end.date() - self.excursion.date.date()).days

    @property
    def duration(self):
        start, end = self.excursion.date, self.excursion.end
        full_days = max(self.night_count - 1, 0)
        if start.date() == end.date():
            hours = max(end.hour - start.hour, 0)
            return full_days + (1.0 if hours >= 6 else 0.5)
        return full_days + (1.0 if start.hour <= 12 else 0.5) + (1.0 if end.hour >= 12 else 0.5)

    @property
    def approved_staff_count(self):
        count = len(self.participants)
        if count < 4:
            base = 0
        elif count <= 7:
            base = 2
        else:
            base = 2 + math.ceil((count - 7) / 7)
        return base + self.excursion.approved_extra_youth_leader_count

    @property
    def real_staff_count(self):
        return min(len(self.leaders), self.approved_staff_count)

    def old_participant_count(self, on):
        return sum(
            1 for member in self.participants if (_age(member.birth_date, on) or 0) >= ORG_FEE_AGE
        )

    @property
    def qualification(self):
        return self.proposal is not None and self.proposal.goal == LJP_QUALIFICATION

    @property
    def theoretic_ljp_participant_count(self):
        if self.qualification:
            correct_age = self.participants
        else:
            start = self.excursion.date.replace(tzinfo=None)
            correct_age = {
                member
                for member in self.participants
                if 6 <= (_age(member.birth_date, start) or 0) < 27
            }
        return min(len(self.participants), math.floor(5 / 4 * len(correct_age))) + len(self.leaders)

    @property
    def ljp_duration(self):
        hours = defaultdict(int)
        for intervention in self.interventions:
            hours[intervention.date_start.astimezone(UTC).date()] += intervention.duration or 0
        seminar_days = sum(1.0 if h >= 5 else 0.5 if h >= 2.5 else 0.0 for h in hours.values())
        return min(self.duration, seminar_days)


def _ljp_share(tax, not_covered, staff):
    """90 % of what the trip cost its organisers, in 2.0's binary floats.

    The same operations as ``ljp_share`` in the reference ruleset (and as 2.0's
    ``paid_ljp_contributions``): with no tax, 90 % of an amount ending in five
    cents is an exact half cent, and only the float product says which way 2.0
    rounded it.
    """
    return (1 - float(tax)) * float(0.9) * (float(not_covered) + float(staff))


def _split(apps, statement):
    """The 2.0 payout of ``statement``, as ``(category, source, destination, cents, ...)``.

    A party is a member id, ``"section"`` or ``"participants"``. The order is
    the one the rules write today, so the rows read like a statement settled
    after the upgrade.
    """
    Member = apps.get_model("members", "Member")
    Bill = apps.get_model("finance", "Bill")
    params = statement.ruleset_snapshot["params"]

    def setting(key):
        return float(params[key])

    answers = statement.inputs or {}
    members = Member.objects.in_bulk(
        [
            pk
            for pk in [
                *answers.get("allowance_to", []),
                answers.get("subsidy_to"),
                answers.get("ljp_to"),
            ]
            if pk
        ]
    )
    allowance_to = sorted(pk for pk in answers.get("allowance_to", []) if pk in members)
    subsidy_to = answers.get("subsidy_to") if answers.get("subsidy_to") in members else None
    ljp_to = answers.get("ljp_to") if answers.get("ljp_to") in members else None

    bills = list(Bill.objects.filter(statement_id=statement.pk).order_by("pk"))
    split = []
    for bill in bills:
        if bill.costs_covered:
            split.append(
                (
                    "bill",
                    "section",
                    bill.paid_by_id or "participants",
                    _cents(bill.amount),
                    bill.short_description,
                    "",
                )
            )
    if statement.excursion_id is None:
        return split

    trip = _Trip(apps, statement.excursion)
    duration = trip.duration
    per_leader = _money(duration * setting("ALLOWANCE_PER_DAY"))
    for leader in allowance_to:
        split.append(
            (
                "allowance",
                "section",
                leader,
                _cents(per_leader),
                "Aufwandsentschädigung",
                f"{duration} Tage × {params['ALLOWANCE_PER_DAY']} €",
            )
        )

    subsidies = Decimal(0)
    refinanced = trip.real_staff_count
    if subsidy_to is not None:
        rate = (
            "AID_PER_KM_TRAIN"
            if trip.excursion.tour_approach in TRAIN_RATE_APPROACHES
            else "AID_PER_KM_CAR"
        )
        travel = _money(trip.excursion.kilometers_traveled * setting(rate))
        night_cost = Decimal(str(answers.get("night_cost") or 0))
        per_night = min(night_cost, Decimal(setting("MAX_NIGHT_COST")))
        subsidies = (travel + trip.night_count * per_night) * refinanced
        split.append(
            (
                "subsidy",
                "section",
                subsidy_to,
                _cents(subsidies),
                "Zuschuss zu Anreise und Übernachtung",
                f"({trip.excursion.kilometers_traveled} km × {params[rate]} € + "
                f"{trip.night_count} × {min(night_cost, Decimal(params['MAX_NIGHT_COST']))} €) × {refinanced}",
            )
        )

    if (subsidy_to is not None or allowance_to) and not trip.qualification:
        paid_on = (statement.confirmed_date or timezone.now()).date()
        older = trip.old_participant_count(paid_on)
        fee = _money(setting("EXCURSION_ORG_FEE") * duration * older)
        if fee:
            split.append(
                (
                    "org_fee",
                    subsidy_to or allowance_to[0],
                    "section",
                    _cents(fee),
                    "Organisationsbeitrag",
                    f"{older} Teilnehmende ab {ORG_FEE_AGE} × {duration} Tage × "
                    f"{params['EXCURSION_ORG_FEE']} €",
                )
            )

    if ljp_to is not None:
        ljp = 0
        if trip.proposal is not None and trip.theoretic_ljp_participant_count >= 5:
            tax = setting("LJP_TAX")
            not_covered = float(sum((b.amount for b in bills if not b.costs_covered), Decimal(0)))
            staff = per_leader * len(allowance_to) + subsidies
            # 2.0's `ljp_participant_count` is the theoretic count unless fewer
            # than five people came, which the condition above already rules out.
            ljp = min(
                (1 - tax)
                * setting("LJP_CONTRIBUTION_PER_DAY")
                * trip.theoretic_ljp_participant_count
                * trip.ljp_duration,
                _ljp_share(tax, not_covered, staff),
                not_covered,
            )
        split.append(("ljp", "section", ljp_to, _cents(ljp), "LJP-Beitrag", ""))
    return split


def _per_member(split):
    owed = defaultdict(int)
    for _category, source, destination, cents, _label, _explanation in split:
        if isinstance(destination, int):
            owed[destination] += cents
        if isinstance(source, int):
            owed[source] -= cents
    return {member: cents for member, cents in owed.items() if cents}


def _paid(apps, statement):
    Transaction = apps.get_model("finance", "Transaction")
    paid = defaultdict(int)
    for booked in Transaction.objects.filter(statement_id=statement.pk):
        paid[booked.member_id] += int((booked.amount * 100).to_integral_value())
    return {member: cents for member, cents in paid.items() if cents}


def _party(prefix, party, names):
    if isinstance(party, int):
        return {
            f"{prefix}_kind": "member",
            f"{prefix}_member_id": party,
            f"{prefix}_name": names[party],
        }
    return {f"{prefix}_kind": party, f"{prefix}_member_id": None, f"{prefix}_name": ""}


def categorise(apps, schema_editor):
    Statement = apps.get_model("finance", "Statement")
    Obligation = apps.get_model("finance", "Obligation")
    Member = apps.get_model("members", "Member")

    for statement in Statement.objects.filter(status=CONFIRMED).order_by("pk").iterator():
        rows = list(
            Obligation.objects.filter(statement_id=statement.pk, superseded_at=None).order_by(
                "position", "pk"
            )
        )
        if not rows or rows[0].category != LEGACY:
            continue
        split = _split(apps, statement)
        expected, paid = _per_member(split), _paid(apps, statement)
        if expected != paid:
            logger.warning(
                "statement %s (%s) keeps its legacy obligations: the 2.0 figures pay %s "
                "but the transactions paid %s (cents per member id)",
                statement.pk,
                statement.short_description,
                expected,
                paid,
            )
            continue
        if not split:
            continue

        # MySQL runs migrations outside a transaction. Without one here, a
        # crash between superseding the legacy rows and writing their
        # replacements would leave the statement with no live rows, and a
        # rerun skips a statement without them.
        with transaction.atomic(using=schema_editor.connection.alias):
            _replace(Obligation, Member, statement, rows, split)


def _replace(Obligation, Member, statement, rows, split):
    """Supersede ``rows`` and write ``split`` with its balance row in their place."""
    parties = {party for row in split for party in row[1:3] if isinstance(party, int)}
    names = {
        member.pk: f"{member.prename} {member.lastname}".strip()
        for member in Member.objects.filter(pk__in=parties)
    }
    frozen_at, version = rows[0].frozen_at, rows[0].rule_version
    Obligation.objects.filter(pk__in=[row.pk for row in rows]).update(superseded_at=timezone.now())
    written = []
    net = 0
    for position, (category, source, destination, cents, label, explanation) in enumerate(split):
        net += cents if source == "section" else -cents if destination == "section" else 0
        written.append(
            Obligation(
                statement_id=statement.pk,
                position=position,
                **_party("source", source, names),
                **_party("destination", destination, names),
                amount_cents=cents,
                category=category,
                label=label[:200],
                explanation=explanation,
                rule_id=LEGACY,
                rule_version=version,
                frozen_at=frozen_at,
            )
        )
    written.append(
        Obligation(
            statement_id=statement.pk,
            position=len(split),
            source_kind="participants" if net >= 0 else "section",
            destination_kind="section" if net >= 0 else "participants",
            amount_cents=abs(net),
            category="participant_contribution",
            rule_id="balance",
            rule_version=version,
            frozen_at=frozen_at,
        )
    )
    Obligation.objects.bulk_create(written)


def uncategorise(apps, _schema_editor):
    """Put the ``legacy`` rows back in charge, and drop what replaced them."""
    Obligation = apps.get_model("finance", "Obligation")
    statements = set(
        Obligation.objects.filter(category=LEGACY, superseded_at__isnull=False).values_list(
            "statement_id", flat=True
        )
    )
    for statement_id in statements:
        Obligation.objects.filter(statement_id=statement_id, superseded_at=None).delete()
        # A paid statement is never resolved again, so whatever is superseded
        # here, this migration superseded: the legacy rows and their balance.
        Obligation.objects.filter(statement_id=statement_id).update(superseded_at=None)


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0026_rebind_rejected_drafts"),
        ("members", "0053_create_youth_leader_group"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(categorise, uncategorise)]
