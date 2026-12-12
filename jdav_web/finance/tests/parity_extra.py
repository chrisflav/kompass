"""Parity under the numbers a stock deployment really runs with, and the LJP cent.

:mod:`finance.tests.parity` compares the ported rules with Kompass 2.0's
arithmetic under :data:`~finance.tests.parity.HEIDELBERG_PARAMETERS`, whose
``LJP_TAX`` is ``0.2``. A deployment without an ``[LJP] tax`` entry runs with
``0`` (``settings.LJP_TAX``'s default), and that difference is not cosmetic:
with a tax of ``0.2`` the LJP's 90 % share is ``0.72 ×`` an amount in cents,
which never lands on a half cent; with no tax it is ``0.9 ×``, which does
whenever the amount ends in five cents. That is where the port moved money:
it computed the share exactly and rounded the half down (``80.05 € → 72.04 €``)
where 2.0 rounded its binary float (``72.05 €``).

No rounding mode fixes that, because 2.0's float went either way with the bit
pattern: ``0.9 × 100.05`` came out just above the half (``90.05``), ``0.9 ×
0.95`` just below it (``0.85``). So the rules compute the share the way 2.0 did
(:func:`finance.rulesets.heidelberg.ljp_share`), and this module proves it to
the cent over many generated amounts against :func:`v201_ljp`, a copy of
2.0's formula.
"""

import random
from decimal import Decimal
from decimal import ROUND_HALF_DOWN
from decimal import ROUND_HALF_UP

from django.test import override_settings
from django.test import SimpleTestCase
from django.test import TestCase
from finance.engine import evaluate
from finance.engine.cases import answered
from finance.engine.cases import parse_case
from finance.rulesets.heidelberg import cents
from finance.rulesets.heidelberg import ljp_share
from finance.rulesets.heidelberg import ruleset as reference
from finance.tests.parity import build
from finance.tests.parity import HEIDELBERG_PARAMETERS
from finance.tests.parity import legacy
from finance.tests.parity import Scenario
from finance.tests.parity import SCENARIOS
from finance.tests.parity import Trip
from finance.tests.parity import with_parameters
from members.models import FAHRGEMEINSCHAFT_ANREISE
from members.models import LJPProposal
from utils import cvt_to_decimal

#: What a deployment without an ``[LJP] tax`` entry runs with:
#: ``settings.LJP_TAX`` defaults to ``0``, everything else is as in
#: :data:`~finance.tests.parity.HEIDELBERG_PARAMETERS`.
STOCK_PARAMETERS = {**HEIDELBERG_PARAMETERS, "LJP_TAX": 0}

#: Scenarios :data:`~finance.tests.parity.SCENARIOS` does not cover.
EXTRA_SCENARIOS = (
    # 0.9 × 80.05 = 72.045: 2.0 paid 72.05.
    Scenario(
        name="LJP at 90 % of costs ending in five cents, no tax",
        trip=Trip(
            nights=3,
            kilometers=120,
            leaders=2,
            participant_ages=(14, 15, 16, 17, 18, 19, 20, 21, 22),
            ljp_goal=LJPProposal.LJP_PARTICIPATION,
            interventions=(6.0, 6.0, 6.0),
        ),
        bills=(("Material", "80.05", False, True),),
        ljp=True,
    ),
    # 0.9 × 0.95 = 0.855: 2.0 paid 0.85, so rounding half up is no fix either.
    Scenario(
        name="LJP at 90 % of costs whose float is below the half",
        trip=Trip(
            nights=3,
            kilometers=120,
            leaders=2,
            participant_ages=(14, 15, 16, 17, 18, 19, 20, 21, 22),
            ljp_goal=LJPProposal.LJP_PARTICIPATION,
            interventions=(6.0, 6.0, 6.0),
        ),
        bills=(("Material", "0.95", False, True),),
        ljp=True,
    ),
    Scenario(
        name="LJP at 90 % of staff + costs, odd kilometres by car",
        trip=Trip(
            nights=2,
            kilometers=333,
            approach=FAHRGEMEINSCHAFT_ANREISE,
            leaders=2,
            participant_ages=(14, 15, 16, 17, 18, 19, 20, 21, 22),
            ljp_goal=LJPProposal.LJP_ENVIRONMENT,
            interventions=(6.0, 6.0, 6.0),
        ),
        bills=(("Hütte", "101.15", False, True),),
        night_cost="10.45",
        subsidy=True,
        allowance_to=1,
        ljp=True,
    ),
    Scenario(
        name="more leaders claim than the ratio admits",
        trip=Trip(nights=2, kilometers=95, leaders=5, participant_ages=(14, 15, 16)),
        night_cost="11.00",
        allowance_to=5,
        subsidy=True,
    ),
    Scenario(
        name="uncovered bill without payer and a covered bill",
        trip=Trip(nights=1, leaders=1, participant_ages=(14, 15, 16, 17, 18)),
        bills=(("Bus", "12.35", True, True), ("Snack", "3.33", False, False)),
        allowance_to=1,
    ),
)


def v201_ljp(*, tax, per_day, participants, duration, not_covered, staff):
    """``Statement.paid_ljp_contributions`` at v2.0.1, on plain numbers.

    ``finance/models.py`` there, past the proposal and cutoff checks:
    ``_get_setting`` returned floats, the two money figures went through
    ``float()``, and ``utils.cvt_to_decimal`` rounded the result once.
    """
    tax, per_day = float(tax), float(per_day)
    return cvt_to_decimal(
        min(
            (1 - tax) * per_day * participants * float(duration),
            (1 - tax) * 0.9 * (float(not_covered) + float(staff)),
            float(not_covered),
        )
    )


def _decimals(figures):
    """``figures`` with every number as the ``Decimal`` its text reads as.

    2.0's figures are a mix of ``int``, ``float`` and unquantised ``Decimal``;
    ``Decimal(str(...))`` is how :mod:`finance.tests.parity` compares them too.
    """
    if isinstance(figures, dict):
        return {key: _decimals(value) for key, value in figures.items()}
    return Decimal(str(figures))


def _amount(rng, high):
    return Decimal(rng.randint(1, high)) / 100


class LJPRoundingTestCase(SimpleTestCase):
    """The LJP contribution against 2.0's formula, cent for cent."""

    #: Taxes worth trying: the default, the suite's, and ones with many ties.
    TAXES = ("0", "0.1", "0.19", "0.2", "0.25", "0.5")

    def test_the_share_alone_over_every_cent_up_to_two_thousand_euros(self):
        for tax in ("0", "0.1", "0.2"):
            with self.subTest(tax=tax):
                moved = [
                    amount
                    for amount in (Decimal(n) / 100 for n in range(1, 200_000))
                    if cents(ljp_share(Decimal(tax), amount, Decimal("0.00")))
                    != cvt_to_decimal((1 - float(tax)) * 0.9 * float(amount))
                ]
                self.assertEqual(moved, [])

    def test_the_share_of_costs_and_staff_together(self):
        """2.0 added the two as floats, which the share has to do as well."""
        rng = random.Random(658)
        for _ in range(50_000):
            tax = Decimal(rng.choice(self.TAXES))
            out_of_pocket, staff = _amount(rng, 500_000), _amount(rng, 200_000)
            self.assertEqual(
                cents(ljp_share(tax, out_of_pocket, staff)),
                cvt_to_decimal((1 - float(tax)) * 0.9 * (float(out_of_pocket) + float(staff))),
                (tax, out_of_pocket, staff),
            )

    def test_no_rounding_mode_would_have_done(self):
        """Why the share is not ``Decimal`` arithmetic with a better mode."""
        exact = Decimal("0.9") * Decimal("100.05")
        self.assertEqual(exact.quantize(Decimal("0.01"), ROUND_HALF_DOWN), Decimal("90.04"))
        self.assertEqual(cvt_to_decimal(0.9 * 100.05), Decimal("90.05"))
        exact = Decimal("0.9") * Decimal("0.95")
        self.assertEqual(exact.quantize(Decimal("0.01"), ROUND_HALF_UP), Decimal("0.86"))
        self.assertEqual(cvt_to_decimal(0.9 * 0.95), Decimal("0.85"))

    def _context(self, rng):
        """A random statement claiming the LJP, as a case would describe it."""
        leaders = [1, 2, 3]
        inputs = {"ljp_to": 3, "night_cost": str(_amount(rng, 3000))}
        if rng.random() < 0.3:
            inputs["allowance_to"] = leaders[: rng.randint(1, 2)]
        if rng.random() < 0.3:
            inputs["subsidy_to"] = 1
        bills = [
            {"amount": str(_amount(rng, 40_000)), "covered": rng.random() < 0.3, "payer": 1}
            for _ in range(rng.randint(1, 3))
        ]
        if rng.random() < 0.5:
            # The ties: an uncovered amount ending in five cents.
            bills.append({"amount": f"{rng.randint(0, 400)}.{rng.randint(0, 9)}5", "payer": 1})
        participants = rng.randint(5, 20)
        nights = rng.randint(0, 6)
        return parse_case(
            {
                "params": {
                    "ALLOWANCE_PER_DAY": rng.choice(("22", "25", "21.5")),
                    "MAX_NIGHT_COST": "11",
                    "AID_PER_KM_TRAIN": "0.15",
                    "AID_PER_KM_CAR": "0.10",
                    "EXCURSION_ORG_FEE": "10",
                    "LJP_CONTRIBUTION_PER_DAY": rng.choice(("25", "20", "30")),
                    "LJP_TAX": rng.choice(self.TAXES),
                },
                "inputs": inputs,
                "bills": bills,
                "excursion": {
                    "duration": str(max(nights, 1) + rng.choice((0, 0.5))),
                    "nights": nights,
                    "kilometers": rng.randint(0, 999),
                    "approach": rng.choice(("muscle", "public", "car")),
                    "leaders": leaders,
                    "staff_count": 3,
                    "approved_staff_count": 2,
                    "participants": [
                        {"member": 10 + index, "age": rng.randint(8, 26)}
                        for index in range(participants)
                    ],
                    "ljp": {
                        "goal": "environment",
                        "participant_count": participants,
                        "theoretic_participant_count": participants,
                        "duration": str(rng.randint(1, 2 * (nights + 1)) / 2),
                    },
                },
            },
            name="generated",
        )

    def test_whole_statements_against_the_v201_formula(self):
        """The rules end to end: whichever of the three caps wins, 2.0's cent."""
        rng = random.Random(201)
        capped_by_share = 0
        for _ in range(3000):
            case = self._context(rng)
            result = evaluate(reference, answered(reference, case))
            self.assertFalse(result.errors)
            by_category = {}
            for transfer in result.transfers:
                by_category.setdefault(transfer.category, []).append(transfer.amount)
            ctx = case.context
            params, ljp = ctx.params, ctx.excursion.ljp
            not_covered = sum(bill.amount for bill in ctx.bills if not bill.covered)
            staff = sum(by_category.get("allowance", []) + by_category.get("subsidy", []))
            expected = v201_ljp(
                tax=params.LJP_TAX,
                per_day=params.LJP_CONTRIBUTION_PER_DAY,
                participants=ljp.participant_count,
                duration=ljp.duration,
                not_covered=not_covered,
                staff=staff,
            )
            self.assertEqual(by_category["ljp"], [expected], case)
            share = ljp_share(params.LJP_TAX, not_covered, staff)
            allowed = (
                (1 - params.LJP_TAX)
                * params.LJP_CONTRIBUTION_PER_DAY
                * ljp.participant_count
                * ljp.duration
            )
            if share < min(allowed, not_covered):
                capped_by_share += 1
        # The 90 % share is what most of them are capped by, so this is not
        # a test of the other two caps only.
        self.assertGreater(capped_by_share, 1000, capped_by_share)


class StockParityTestCase(TestCase):
    """:mod:`finance.tests.parity`'s comparison under the stock tax, and more."""

    maxDiff = None

    def _compare(self, parameters, scenarios):
        """Every figure and payout target of ``scenarios``, before against after."""
        with override_settings(**parameters):
            with_parameters(parameters)
            for scenario in scenarios:
                with self.subTest(scenario=scenario.name):
                    statement = build(scenario)
                    result = statement.rule_result
                    before = {
                        "allowance": legacy.total_allowance(statement),
                        "subsidy": legacy.total_subsidies(statement),
                        "org_fee": legacy.total_org_fee(statement),
                        "ljp": legacy.paid_ljp_contributions(statement),
                        "total": legacy.total(statement),
                        "targets": {
                            member.pk: amount
                            for member, amount in legacy.targets(statement).items()
                            if amount != 0
                        },
                    }
                    after = {
                        "allowance": result.total_of("allowance"),
                        "subsidy": result.total_of("subsidy"),
                        "org_fee": result.total_of("org_fee"),
                        "ljp": result.total_of("ljp"),
                        "total": statement.total,
                        "targets": {
                            issue.member.pk: issue.target for issue in statement.transaction_issues
                        },
                    }
                    self.assertEqual(_decimals(before), _decimals(after))

    def test_the_stock_numbers(self):
        self._compare(STOCK_PARAMETERS, SCENARIOS + EXTRA_SCENARIOS)

    def test_the_extra_scenarios_under_the_suites_numbers(self):
        self._compare(HEIDELBERG_PARAMETERS, EXTRA_SCENARIOS)

    def test_the_cent_the_port_had_moved(self):
        with override_settings(**STOCK_PARAMETERS):
            with_parameters(STOCK_PARAMETERS)
            for scenario, paid in zip(EXTRA_SCENARIOS[:2], ("72.05", "0.85"), strict=True):
                with self.subTest(scenario=scenario.name):
                    self.assertEqual(build(scenario).rule_result.total_of("ljp"), Decimal(paid))

    def test_a_submitted_statement_keeps_its_numbers_after_a_settings_change(self):
        with override_settings(**STOCK_PARAMETERS):
            with_parameters(STOCK_PARAMETERS)
            statement = build(EXTRA_SCENARIOS[2])
            statement.submit(submitter=statement.excursion.jugendleiter.first())
            before = legacy.total(statement)
        with override_settings(**{**STOCK_PARAMETERS, "ALLOWANCE_PER_DAY": 30, "LJP_TAX": 0.5}):
            statement.refresh_from_db()
            self.assertEqual(Decimal(str(before)), statement.total)
