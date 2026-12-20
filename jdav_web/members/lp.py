"""A small, exact linear-programming solver for the audit of the anonymised tables.

:func:`ranges` gives the smallest and the largest value each of some
variables can take over ``{x >= 0 : constraints}``. It is a two-phase simplex
method on integers, so the bounds are exact fractions, with Bland's rule, so
that it always ends. The problems of :mod:`members.anonymised` have at most a
few hundred variables; they are split into the groups of variables that share
a constraint, and the bounds of a group are found one after the other from the
same feasible basis.
"""

import math
from collections import defaultdict
from fractions import Fraction

LE, EQ, GE = "<=", "=", ">="
HOLDS = {LE: lambda a, b: a <= b, EQ: lambda a, b: a == b, GE: lambda a, b: a >= b}


class Infeasible(Exception):
    """No ``x >= 0`` satisfies the constraints."""


class Tableau:
    """``rows[i]·x = rhs[i]`` with ``basis[i]`` basic in row ``i``, all ``rhs >= 0``.

    A row is a sparse ``{column: int}`` divided by ``scales[i]`` (> 0), so that
    every entry stays an exact integer; a pivot changes only the rows that
    hold its column. Columns are numbered; Bland's rule takes the lowest.
    """

    def __init__(self, rows, rhs, basis):
        self.rows, self.rhs, self.basis = rows, rhs, basis
        self.scales = [1] * len(rows)

    def pivot(self, r, j, objective=None):
        """Make column ``j`` basic in row ``r``, and eliminate it from the other
        rows and from ``objective`` (``[row, rhs, scale]``)."""
        row, value = self.rows[r], self.rhs[r]
        if row[j] < 0:  # only where rhs[r] is 0
            row, value = {c: -v for c, v in row.items()}, -value
        self.rows[r], self.rhs[r], self.scales[r] = reduce(row, value, row[j])
        for i, other in enumerate(self.rows):
            if i != r and j in other:
                self.rows[i], self.rhs[i], self.scales[i] = eliminate(
                    other, self.rhs[i], self.scales[i], row, value, j
                )
        if objective is not None and j in objective[0]:
            objective[:] = eliminate(*objective, row, value, j)
        self.basis[r] = j

    def minimise(self, costs, stop=None):
        """Minimise ``costs·x`` from the current basis: the optimum, or ``None`` if unbounded.

        Once a basis reaches ``stop`` or less, its value is returned at once.
        """
        # The reduced costs and minus the value, over a common scale.
        objective = [dict(costs), 0, 1]
        for r, b in enumerate(self.basis):
            if b in objective[0]:
                objective[:] = eliminate(*objective, self.rows[r], self.rhs[r], b)
        while True:
            value = Fraction(-objective[1], objective[2])
            if stop is not None and value <= stop:
                return value
            entering = min((c for c, v in objective[0].items() if v < 0), default=None)
            if entering is None:
                return value
            ratios = [
                (Fraction(self.rhs[r], row[entering]), self.basis[r], r)
                for r, row in enumerate(self.rows)
                if row.get(entering, 0) > 0
            ]
            if not ratios:
                return None
            self.pivot(min(ratios)[2], entering, objective)


def reduce(row, value, scale):
    """``row``, ``value`` and ``scale`` (> 0) divided by their greatest common divisor."""
    g = math.gcd(scale, value, *row.values())
    if g == 1:
        return row, value, scale
    return {c: v // g for c, v in row.items()}, value // g, scale // g


def eliminate(row, value, scale, pivot_row, pivot_value, j):
    """``row`` minus the multiple of ``pivot_row`` that clears column ``j``
    (``pivot_row[j] > 0``)."""
    a, f = pivot_row[j], row[j]
    out = {c: v * a for c, v in row.items()}
    for c, v in pivot_row.items():
        new = out.get(c, 0) - f * v
        if new:
            out[c] = new
        else:
            out.pop(c, None)
    return reduce(out, value * a - f * pivot_value, scale * a)


def feasible(constraints, n):
    """A :class:`Tableau` of ``constraints`` over ``n`` variables in a feasible basis.

    ``constraints`` are ``({column: coefficient}, sense, rhs)`` with integer
    coefficients and right-hand sides.
    """
    rows, rhs, basis, artificial = [], [], [], []
    columns = n
    for coefficients, sense, value in constraints:
        row = {c: v for c, v in coefficients.items() if v}
        if sense != EQ:
            # A slack: + for "<=", - for ">=".
            row[columns] = 1 if sense == LE else -1
            columns += 1
        if value < 0 or (value == 0 and sense == GE):
            # Turned so that the right-hand side is not negative, and so that
            # a slack can start in the basis wherever it may.
            row, value = {c: -v for c, v in row.items()}, -value
        rows.append(row)
        rhs.append(value)
        slack = columns - 1
        basis.append(slack if sense != EQ and row[slack] == 1 else None)
    for r, b in enumerate(basis):
        if b is None:
            rows[r][columns] = 1
            basis[r] = columns
            artificial.append(columns)
            columns += 1
    tableau = Tableau(rows, rhs, basis)
    if artificial and tableau.minimise(dict.fromkeys(artificial, 1)) != 0:
        raise Infeasible
    first = min(artificial, default=columns)
    # Drive the artificial variables left in the basis (at 0) out, or drop their row.
    for r in reversed(range(len(rows))):
        if tableau.basis[r] >= first:
            column = min((c for c in tableau.rows[r] if c < first), default=None)
            if column is None:
                del tableau.rows[r], tableau.rhs[r], tableau.basis[r]
            else:
                tableau.pivot(r, column)
    tableau.rows = [{c: v for c, v in row.items() if c < first} for row in tableau.rows]
    return tableau


def groups(constraints):
    """``{variable: group}``: the constraints split into groups that share no variable."""
    parent = {}

    def find(v):
        while parent.setdefault(v, v) != v:
            parent[v] = parent[parent[v]]
            v = parent[v]
        return v

    for coefficients, _sense, _rhs in constraints:
        first, *others = coefficients
        for other in others:
            parent[find(other)] = find(first)
    found = defaultdict(list)
    for constraint in constraints:
        found[find(next(iter(constraint[0])))].append(constraint)
    return {v: found[find(v)] for v in parent}


def ranges(constraints, targets, enough=None):
    """``(target, (smallest, largest))`` over ``x >= 0`` satisfying ``constraints``,
    one target after the other, as an iterator.

    ``constraints`` are ``({variable: coefficient}, sense, rhs)`` with integer
    coefficients and right-hand sides and sense ``"<="``, ``"="`` or ``">="``;
    a variable is any hashable. Where a target is unbounded, the largest is
    ``None``; a target in no constraint is unbounded. With ``enough``, the
    largest is looked for only until it is ``enough`` above the smallest
    rounded up: a value that far up is given then, which some ``x`` reaches.
    Raises :class:`Infeasible`.
    """
    for coefficients, sense, rhs in constraints:
        if not any(coefficients.values()) and not HOLDS[sense](0, rhs):
            raise Infeasible
    group_of = groups([(c, s, r) for c, s, r in constraints if any(c.values())])
    tableaux = {}
    for target in targets:
        group = group_of.get(target)
        if group is None:
            yield target, (0, None)
            continue
        if id(group) not in tableaux:
            names = list(dict.fromkeys(v for c, _s, _r in group for v in c))
            index = {name: i for i, name in enumerate(names)}
            rows = [({index[v]: a for v, a in c.items()}, s, r) for c, s, r in group]
            tableaux[id(group)] = (feasible(rows, len(names)), index)
        tableau, index = tableaux[id(group)]
        low = tableau.minimise({index[target]: 1})
        stop = None if enough is None else -(math.ceil(low) + enough)
        high = tableau.minimise({index[target]: -1}, stop)
        yield target, (low, None if high is None else -high)
