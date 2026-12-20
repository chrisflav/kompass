"""The exact linear-programming solver of the anonymised tables' audit."""

import itertools
import math
import random
from fractions import Fraction

from django.test import SimpleTestCase
from members import lp

#: A box no test problem's vertices reach: what grows with it is unbounded.
FAR = 10**6


def solve(matrix, rhs):
    """The solution of the square system ``matrix·x = rhs``, or ``None`` if singular."""
    n = len(matrix)
    rows = [[Fraction(v) for v in row] + [Fraction(b)] for row, b in zip(matrix, rhs, strict=True)]
    for column in range(n):
        pivot = next((r for r in range(column, n) if rows[r][column]), None)
        if pivot is None:
            return None
        rows[column], rows[pivot] = rows[pivot], rows[column]
        for r in range(n):
            if r != column and rows[r][column]:
                factor = rows[r][column] / rows[column][column]
                rows[r] = [a - factor * b for a, b in zip(rows[r], rows[column], strict=True)]
    return [rows[i][n] / rows[i][i] for i in range(n)]


def brute_force(n, constraints, target, far=FAR):
    """``(smallest, largest)`` of ``x[target]`` by trying every vertex, ``None`` if infeasible.

    The variables are boxed by ``far``.
    """
    rows = []
    for coefficients, sense, value in constraints:
        row = [coefficients.get(i, 0) for i in range(n)]
        if sense in (lp.LE, lp.EQ):
            rows.append((row, value, sense == lp.EQ))
        if sense == lp.GE:
            rows.append(([-v for v in row], -value, False))
    for i in range(n):
        unit = [int(i == j) for j in range(n)]
        rows.append(([-v for v in unit], 0, False))
        rows.append((unit, far, False))
    values = []
    for chosen in itertools.combinations(rows, n):
        x = solve([row for row, _v, _eq in chosen], [v for _row, v, _eq in chosen])
        if x is None:
            continue
        if all(
            (sum(a * b for a, b in zip(row, x, strict=True)) == v)
            if eq
            else (sum(a * b for a, b in zip(row, x, strict=True)) <= v)
            for row, v, eq in rows
        ):
            values.append(x[target])
    if not values:
        return None
    return min(values), max(values)


def random_problem(rng, n):
    constraints = []
    for _constraint in range(rng.randint(1, 4)):
        coefficients = {i: rng.randint(-3, 3) for i in rng.sample(range(n), rng.randint(1, n))}
        sense = rng.choice([lp.LE, lp.EQ, lp.GE, lp.GE])
        constraints.append((coefficients, sense, rng.randint(-4, 6)))
    return constraints


class RangesTestCase(SimpleTestCase):
    def test_against_every_vertex_on_random_problems(self):
        rng = random.Random(11)
        checked = 0
        for _run in range(400):
            n = rng.randint(1, 3)
            constraints = random_problem(rng, n)
            expected = [brute_force(n, constraints, i) for i in range(n)]
            farther = [brute_force(n, constraints, i, 2 * FAR) for i in range(n)]
            if expected[0] is None:
                with self.assertRaises(lp.Infeasible):
                    list(lp.ranges(constraints, range(n)))
                continue
            for target, (low, high) in lp.ranges(constraints, range(n)):
                smallest, largest = expected[target]
                if largest != farther[target][1]:
                    self.assertEqual((low, high), (smallest, None), constraints)
                else:
                    self.assertEqual((low, high), (smallest, largest), constraints)
                    checked += 1
        self.assertGreater(checked, 100)

    def test_an_interval(self):
        # x + y = 7, x <= 5, y >= 3: x in [0, 4], y in [3, 7].
        constraints = [({"x": 1, "y": 1}, lp.EQ, 7), ({"x": 1}, lp.LE, 5), ({"y": 1}, lp.GE, 3)]
        self.assertEqual(dict(lp.ranges(constraints, ["x", "y"])), {"x": (0, 4), "y": (3, 7)})

    def test_exact_fractions(self):
        # 3x = 2y, x + y = 5: x = 2, y = 3; 2x + 2y >= 3 with x = y: 3/4.
        self.assertEqual(
            dict(lp.ranges([({"x": 3, "y": -2}, lp.EQ, 0), ({"x": 1, "y": 1}, lp.EQ, 5)], "xy")),
            {"x": (2, 2), "y": (3, 3)},
        )
        constraints = [({"x": 2, "y": 2}, lp.LE, 3), ({"x": 1, "y": -1}, lp.EQ, 0)]
        self.assertEqual(dict(lp.ranges(constraints, "x")), {"x": (0, Fraction(3, 4))})

    def test_unbounded_and_unconstrained(self):
        constraints = [({"x": 1, "y": -1}, lp.GE, 2)]
        self.assertEqual(
            dict(lp.ranges(constraints, ["y", "x", "z"])),
            {"y": (0, None), "x": (2, None), "z": (0, None)},
        )

    def test_enough_stops_the_largest_once_that_far_up(self):
        # x + y = 7, x <= 5: x in [0, 5]; with enough = 2 any largest from 2 will do.
        constraints = [({"x": 1, "y": 1}, lp.EQ, 7), ({"x": 1}, lp.LE, 5)]
        ((_x, (low, high)),) = lp.ranges(constraints, ["x"], enough=2)
        self.assertEqual(low, 0)
        self.assertTrue(2 <= high <= 5)
        # Not that far: the largest is exact.
        self.assertEqual(dict(lp.ranges(constraints, ["x"], enough=6)), {"x": (0, 5)})
        # Below the smallest rounded up, as the smallest may be a fraction.
        constraints = [({"x": 2}, lp.GE, 1), ({"x": 1}, lp.LE, 2)]
        self.assertEqual(dict(lp.ranges(constraints, ["x"], enough=1)), {"x": (Fraction(1, 2), 2)})

    def test_enough_on_random_problems(self):
        rng = random.Random(12)
        for _run in range(200):
            n = rng.randint(1, 3)
            constraints = random_problem(rng, n)
            try:
                exact = dict(lp.ranges(constraints, range(n)))
            except lp.Infeasible:
                continue
            enough = rng.randint(0, 4)
            for target, (low, high) in lp.ranges(constraints, range(n), enough=enough):
                self.assertEqual(low, exact[target][0])
                if exact[target][1] is None or exact[target][1] - math.ceil(low) >= enough:
                    self.assertTrue(high is None or high >= math.ceil(low) + enough)
                    self.assertTrue(exact[target][1] is None or high <= exact[target][1])
                else:
                    self.assertEqual(high, exact[target][1])

    def test_infeasible(self):
        with self.assertRaises(lp.Infeasible):
            list(lp.ranges([({"x": 1}, lp.LE, -1)], ["x"]))
        with self.assertRaises(lp.Infeasible):
            list(lp.ranges([({"x": 1, "y": 1}, lp.EQ, 2), ({"x": 1, "y": 1}, lp.EQ, 3)], "x"))

    def test_redundant_and_degenerate_equations(self):
        # The same equation twice, and one that holds only at 0.
        constraints = [
            ({"x": 1, "y": 1}, lp.EQ, 4),
            ({"x": 2, "y": 2}, lp.EQ, 8),
            ({"z": 1, "w": -1}, lp.EQ, 0),
            ({"z": 1, "w": 1}, lp.LE, 0),
        ]
        self.assertEqual(
            dict(lp.ranges(constraints, "xyzw")),
            {"x": (0, 4), "y": (0, 4), "z": (0, 0), "w": (0, 0)},
        )

    def test_variables_without_a_shared_constraint_are_solved_apart(self):
        found = lp.groups(
            [({"a": 1, "b": 1}, lp.LE, 1), ({"c": 1}, lp.LE, 1), ({"b": 1}, lp.GE, 0)]
        )
        self.assertIs(found["a"], found["b"])
        self.assertIsNot(found["a"], found["c"])
        self.assertEqual(len(found["a"]), 2)
