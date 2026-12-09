"""Benchmark the REST API the way the SPA uses it.

:func:`run` calls every GET route of the API (taken from its OpenAPI schema,
which is also what the SPA's client is generated from) and a few mutations the
SPA makes often, as each of the accounts :mod:`test_data.benchmark.seed`
creates: a superuser, the office and a youth leader. Per route and account it
records the number of database queries, the median and 95th percentile wall
time over several runs, the response size and the status.

Requests go through Django's test client, in process: no web server, no
network, so the time is the application's own (views, serialisation, database
round trips). Mutations run in a transaction that is rolled back after each
call, so a run leaves the database as it found it.

Not for production use: :mod:`test_data.management.commands.benchmark_api`
refuses to run outside debug mode.
"""

import datetime
import json
import re
import statistics
import time
import uuid
from dataclasses import asdict
from dataclasses import dataclass

from contrib.openapi import render_schema
from django.conf import settings
from django.db import connection
from django.db import reset_queries
from django.db import transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.test.utils import override_settings
from django.utils import timezone
from oauth2_provider.models import get_access_token_model
from oauth2_provider.models import get_application_model

from .seed import USERS

#: Routes left out: the public secret-key flows (each needs a fresh key and
#: most consume it), generated documents (pdflatex, measured separately) and
#: the session endpoints of the sign-in flow.
EXCLUDE = (
    re.compile(r"^/api/members/public/.+/\{key\}$"),
    re.compile(r"^/api/members/documents/"),
    re.compile(r"^/api/finance/documents/"),
    re.compile(r"^/api/material/loans/\{loan_id\}/receipt$"),
    re.compile(r"^/api/logindata/(csrf|register)$"),
    re.compile(r"^/api/mailer/public/unsubscribe$"),
)

#: Query strings for routes that need one; ``{name}`` is filled like a path parameter.
QUERY = {
    "/api/material/parts/match": "code=PSA-00000",
    "/api/material/parts/lookup": "code=PSA-00000",
    "/api/members/klettertreff/overview": "ids={klettertreff_id}&group_id={group_id}",
    "/api/finance/rulesets/{ruleset_id}/dry-run": "statement_id={statement_id}",
}


@dataclass
class Measurement:
    method: str
    path: str
    role: str
    status: int
    queries: int
    median_ms: float
    p95_ms: float
    bytes: int


class _Ids:
    """Picks the object a route with path parameters is called for.

    The objects are ones the youth leader may see too (an excursion they lead,
    a member of their group), so all three accounts call the same URL and the
    numbers compare.
    """

    def __init__(self, leader):
        from django.contrib.auth.models import Group as AuthGroup
        from django.contrib.auth.models import User
        from equipment.models import Loan
        from equipment.models import Part
        from equipment.models import ProductType
        from equipment.models import Reservation
        from feedback.models import Feedback
        from finance.models import Bill
        from finance.models import Ledger
        from finance.models import Transaction
        from finance.store import RoleAssignment
        from finance.store import RuleSet
        from ludwigsburgalpin.models import Termin
        from mailer.models import EmailAddress
        from mailer.models import Message
        from material.models import MaterialCategory
        from members.models import ActivityCategory
        from members.models import Freizeit
        from members.models import Group
        from members.models import Klettertreff
        from members.models import LJPProposal
        from members.models import Member
        from members.models import MemberNoteList
        from members.models import MemberTraining
        from members.models import MemberUnconfirmedProxy
        from members.models import MemberWaitingList
        from members.models import TrainingCategory
        from startpage.models import FAQ
        from startpage.models import Image
        from startpage.models import Link
        from startpage.models import MemberOnPost
        from startpage.models import Post

        def first(model, **filters):
            obj = model.objects.filter(**filters).order_by("pk").first()
            return None if obj is None else obj.pk

        group = Group.objects.filter(leiters=leader).order_by("pk").first()
        excursion = (
            Freizeit.objects.filter(jugendleiter=leader, statement__status=0)
            .order_by("-date")
            .first()
        )
        statement = getattr(excursion, "statement", None)
        post = Post.objects.filter(section__isnull=False).order_by("pk").first()
        self.values = {
            "group_id": getattr(group, "pk", None),
            "excursion_id": getattr(excursion, "pk", None),
            "statement_id": getattr(statement, "pk", None),
            "member_id": first(Member, group=group, user__isnull=True),
            "registration_id": first(MemberUnconfirmedProxy),
            "training_id": first(MemberTraining, member=leader),
            "klettertreff_id": first(Klettertreff, group=group),
            "notelist_id": first(MemberNoteList),
            "waiter_id": first(MemberWaitingList),
            "proposal_id": first(LJPProposal),
            "bill_id": first(Bill, statement=statement),
            "transaction_id": first(Transaction),
            "ledger_id": first(Ledger),
            "assignment_id": first(RoleAssignment),
            "ruleset_id": first(RuleSet),
            "address_id": first(EmailAddress),
            "message_id": first(Message, created_by=leader),
            "type_id": first(ProductType),
            "part_id": first(Part),
            "reservation_id": first(Reservation, borrower=leader),
            "loan_id": first(Loan, borrower=leader),
            "termin_id": first(Termin),
            "section_id": getattr(post, "section_id", None),
            "post_id": getattr(post, "pk", None),
            "faq_id": first(FAQ),
            "link_id": first(Link),
            "image_id": first(Image),
            "mop_id": first(MemberOnPost),
            "feedback_id": first(Feedback),
            "user_id": first(User, username=USERS["youth_leader"]),
            "group_name": getattr(Group.objects.filter(show_website=True).first(), "name", None),
            "section_name": getattr(getattr(post, "section", None), "urlname", None),
            "post_name": getattr(post, "urlname", None),
        }
        # The same parameter name means different things on different routes.
        self.by_prefix = {
            "/api/members/activity-categories/": {"category_id": first(ActivityCategory)},
            "/api/members/training-categories/": {"category_id": first(TrainingCategory)},
            "/api/material/categories/": {"category_id": first(MaterialCategory)},
            "/api/logindata/permission-groups/": {"group_id": first(AuthGroup)},
        }

    def url(self, path):
        values = dict(self.values)
        for prefix, override in self.by_prefix.items():
            if path.startswith(prefix):
                values.update(override)
        missing = []

        def fill(match):
            value = values.get(match.group(1))
            if value is None:
                missing.append(match.group(1))
                return match.group(0)
            return str(value)

        url = re.sub(r"\{([a-z_]+)\}", fill, path)
        return None if missing else url


def get_routes():
    """The GET routes of the API, from its OpenAPI schema, minus :data:`EXCLUDE`."""
    schema = json.loads(render_schema())
    return [
        path
        for path, operations in schema["paths"].items()
        if "get" in operations and not any(pattern.search(path) for pattern in EXCLUDE)
    ]


def mutations(ids):
    """``(method, path, body)`` for the mutations the SPA makes most often.

    A body that is a ``list`` of pairs is sent as a multipart form, as the SPA
    sends uploads; anything else as JSON.
    """
    values = ids.values
    return [
        ("PATCH", "/api/members/excursions/{excursion_id}", {"description": "x"}),
        ("PATCH", "/api/members/{member_id}", {"comments": "x"}),
        ("PATCH", "/api/finance/statements/{statement_id}", {"explanation": "x"}),
        (
            "POST",
            "/api/finance/bills",
            [
                ("statement_id", values["statement_id"]),
                ("short_description", "Benchmark"),
                ("amount", "12.50"),
            ],
        ),
        (
            "POST",
            "/api/mailer/messages",
            {"subject": "Benchmark", "content": "x", "to_groups": [values["group_id"]]},
        ),
    ]


def _token(user):
    Application = get_application_model()
    AccessToken = get_access_token_model()
    # The SPA's own application, as the SPA signs in with it: some routes
    # (personal access tokens, second factors) answer only that one.
    application, _ = Application.objects.get_or_create(
        client_id=settings.FRONTEND_OAUTH_CLIENT_ID,
        defaults={
            "name": "benchmark",
            "client_type": Application.CLIENT_CONFIDENTIAL,
            "authorization_grant_type": Application.GRANT_PASSWORD,
            "client_secret": "benchmark",
        },
    )
    token = AccessToken.objects.create(
        user=user,
        application=application,
        token="bench-{}".format(uuid.uuid4().hex),
        expires=timezone.now() + datetime.timedelta(hours=6),
        scope="read write kompass-api",
    )
    return token.token


def _percentile(values, fraction):
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))
    return ordered[index]


def measure(client, method, url, headers, runs, body=None):
    """Call ``url`` ``runs`` times after one warm-up call; a :class:`Measurement` sans role."""
    times = []
    queries = 0
    response = None
    for run in range(runs + 1):
        # The query log is a bounded deque: once full, a capture counts nothing.
        reset_queries()
        with transaction.atomic():
            with CaptureQueriesContext(connection) as ctx:
                started = time.perf_counter()
                if body is None:
                    response = client.generic(method, url, **headers)
                elif isinstance(body, list):
                    response = client.post(url, dict(body), **headers)
                else:
                    response = client.generic(
                        method, url, json.dumps(body), "application/json", **headers
                    )
                elapsed = time.perf_counter() - started
            # Mutations must not change what the next run sees.
            transaction.set_rollback(True)
        if run:
            times.append(elapsed * 1000)
            queries = len(ctx.captured_queries)
    return response.status_code, queries, times, len(response.getvalue())


def run(roles=None, runs=5, routes=None, with_mutations=True, stdout=None):
    """Benchmark every route as every role; a list of :class:`Measurement`."""
    from django.contrib.auth.models import User

    roles = roles or list(USERS)
    leader = User.objects.get(username=USERS["youth_leader"]).member
    ids = _Ids(leader)
    paths = get_routes() if routes is None else routes
    calls = [("GET", path, None) for path in paths]
    if with_mutations:
        calls += mutations(ids)
    results = []
    # A benchmark sends far more requests than any rate limit allows a user.
    with override_settings(API_AUTH_THROTTLE_RATE="1000000/m", API_ANON_THROTTLE_RATE="1000000/m"):
        for role in roles:
            user = User.objects.get(username=USERS[role])
            headers = {"HTTP_AUTHORIZATION": "Bearer {}".format(_token(user))}
            client = Client()
            for method, path, body in calls:
                url = ids.url(path)
                if url is None:
                    continue
                if method == "GET" and path in QUERY:
                    url = "{}?{}".format(url, QUERY[path].format(**ids.values))
                status, queries, times, size = measure(client, method, url, headers, runs, body)
                result = Measurement(
                    method=method,
                    path=path,
                    role=role,
                    status=status,
                    queries=queries,
                    median_ms=round(statistics.median(times), 1),
                    p95_ms=round(_percentile(times, 0.95), 1),
                    bytes=size,
                )
                if stdout is not None:
                    stdout.write(
                        "{role:12} {method:5} {path:70} {status} {queries:5}q {median_ms:8.1f}ms".format(
                            **asdict(result)
                        )
                    )
                results.append(result)
    return results


def markdown(results, compare=None, top=None):
    """``results`` as a Markdown table, slowest first; with the ``compare`` run's numbers."""
    before = {}
    for row in compare or []:
        before[(row["method"], row["path"], row["role"])] = row
    rows = sorted(results, key=lambda r: r.median_ms, reverse=True)
    if top:
        rows = rows[:top]
    if compare is None:
        header = "| Route | Role | Status | Queries | Median ms | p95 ms | KiB |\n|---|---|---:|---:|---:|---:|---:|"
    else:
        header = (
            "| Route | Role | Status | Queries before → after | Median ms before → after | KiB |\n"
            "|---|---|---:|---:|---:|---:|"
        )
    lines = [header]
    for r in rows:
        route = "`{} {}`".format(r.method, r.path)
        kib = "{:.1f}".format(r.bytes / 1024)
        old = before.get((r.method, r.path, r.role))
        if compare is None:
            lines.append(
                "| {} | {} | {} | {} | {} | {} | {} |".format(
                    route, r.role, r.status, r.queries, r.median_ms, r.p95_ms, kib
                )
            )
        else:
            queries = r.queries if old is None else "{} → {}".format(old["queries"], r.queries)
            median = r.median_ms if old is None else "{} → {}".format(old["median_ms"], r.median_ms)
            lines.append(
                "| {} | {} | {} | {} | {} | {} |".format(
                    route, r.role, r.status, queries, median, kib
                )
            )
    return "\n".join(lines)


def database_label():
    vendor = connection.vendor
    if vendor == "mysql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT VERSION()")
            return "MySQL/MariaDB {}".format(cursor.fetchone()[0])
    return vendor


def to_json(results):
    return [asdict(r) for r in results]
