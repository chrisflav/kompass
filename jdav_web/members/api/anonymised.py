"""``/api/anonymised/``: the stored anonymised tables, and feedback minimised and masked.

The only routes an anonymised personal access token reaches (see
``contrib.api.auth.AnonymisedBearer``), and only to read. Ordinary
credentials of the same owner get the same answers. The tables are read from
the snapshots ``members.anonymised`` stored, never computed on request, and
each is served only to the holders of the global right to list what it
counts, so that every reader gets the same numbers. Errors name the parameter
at fault, never its value.

See the development manual's "Anonymised access tokens".
"""

import datetime
import re
from typing import Literal

from contrib.api.auth import AnonymisedBearer
from contrib.api.perms import authorize
from contrib.api.perms import Forbidden
from contrib.api.perms import requires
from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from feedback.models import Feedback
from members import anonymised
from members.models import AnonymisedSnapshot
from members.models import Group
from members.models.anonymised import EVENT_TABLES
from members.models.anonymised import EXCURSION_PARTICIPANTS
from members.models.anonymised import EXCURSIONS
from members.models.anonymised import KLETTERTREFF
from members.models.anonymised import MEMBER_TABLES
from members.models.anonymised import MEMBERS_GROUP_AGE
from members.models.anonymised import MEMBERS_GROUP_GENDER
from members.models.anonymised import TABLES
from ninja import Router
from ninja import Schema

from . import guards

router = Router(auth=AnonymisedBearer())

#: Who may read each table: whoever may already list everything it counts.
TABLE_GUARDS = {
    KLETTERTREFF: guards.guard_view_klettertreff,
    EXCURSIONS: requires("members.view_global_freizeit"),
    EXCURSION_PARTICIPANTS: requires("members.view_global_freizeit"),
    MEMBERS_GROUP_AGE: requires("members.list_global_member"),
    MEMBERS_GROUP_GENDER: requires("members.list_global_member"),
}

#: The largest page of feedback.
MAX_LIMIT = 200

EMAIL_RE = re.compile(r"\S+@\S+\.\w+")
# An optional "+", then digits separated only by spaces, "/", "-" or brackets;
# a phone number if at least six digits. Dates with dots are not one.
PHONE_RE = re.compile(r"\+?(?:\(\s*)?\d(?:[\s/()\-]*\d)+")
PHONE_DIGITS = 6
EMAIL_MASK = "[E-Mail]"
PHONE_MASK = "[Telefon]"


def mask_contacts(text):
    """``text`` with e-mail addresses and phone numbers masked.

    Other runs of six digits or more ("2024 2025", an order number) are masked
    as well; that hides nothing about a person. Names, addresses and
    descriptions cannot be removed reliably and are not attempted.
    """
    text = EMAIL_RE.sub(EMAIL_MASK, text)
    return PHONE_RE.sub(
        lambda match: (
            PHONE_MASK if sum(c.isdigit() for c in match[0]) >= PHONE_DIGITS else match[0]
        ),
        text,
    )


class AnonymisedGroup(Schema):
    id: int
    # The group's name if it is shown on the website, else "Gruppe <ID>".
    name: str


class AnonymisedLabel(Schema):
    key: str
    label: str


class AnonymisedSnapshotInfo(Schema):
    table: str
    period: str
    revision: int
    reason: str
    taken_at: datetime.datetime
    k: int
    algorithm: str


class AnonymisedCatalogue(Schema):
    """What there is to read: groups, age bands, genders, the tables the user may
    read with their snapshots, and whether the feedback list may be read. No counts."""

    groups: list[AnonymisedGroup]
    age_bands: list[AnonymisedLabel]
    genders: list[AnonymisedLabel]
    tables: list[str]
    feedback: bool
    snapshots: list[AnonymisedSnapshotInfo]


class AnonymisedCell(Schema):
    """One cell: its row (a group ID, ``"all"``, ``"none"``, an age band or
    ``"total"``), its column, and its values, ``null`` where suppressed."""

    row: int | str
    column: str
    suppressed: bool
    values: dict[str, int | None]


class AnonymisedTable(Schema):
    """One table of one period, from one revision set."""

    table: str
    period: str
    revision: int
    reason: str
    measures: list[str]
    snapshots: list[AnonymisedSnapshotInfo]
    cells: list[AnonymisedCell]


class AnonymisedFeedbackResponse(Schema):
    message: str
    date: datetime.date


class AnonymisedFeedback(Schema):
    id: int
    message: str
    date: datetime.date
    status: Literal["open", "resolved"]
    responses: list[AnonymisedFeedbackResponse]


class AnonymisedFeedbackPage(Schema):
    count: int
    items: list[AnonymisedFeedback]


def may(request, guard):
    try:
        guard(request)
    except PermissionDenied:
        return False
    return True


def snapshot_info(snapshot):
    return {
        "table": snapshot.table,
        "period": snapshot.period,
        "revision": snapshot.revision,
        "reason": snapshot.reason,
        "taken_at": snapshot.taken_at,
        "k": snapshot.k,
        "algorithm": snapshot.algorithm,
    }


def group_name(group):
    # An internal group may be named after a person.
    return group.name if group.show_website else str(_("Group %(id)s") % {"id": group.pk})


@router.get("/catalogue", response=AnonymisedCatalogue)
def catalogue(request):
    """The groups, age bands and genders the tables use, and the stored snapshots."""
    tables = [table for table in TABLES if may(request, TABLE_GUARDS[table])]
    feedback = request.user.has_perm("feedback.view_feedback")
    if not tables and not feedback:
        raise Forbidden(_("You may read none of the anonymised tables."))
    return {
        "groups": [
            {"id": group.pk, "name": group_name(group)} for group in Group.objects.order_by("pk")
        ],
        "age_bands": [
            {"key": key, "label": str(anonymised.BAND_LABELS[key])} for key in anonymised.BANDS
        ],
        "genders": [
            {"key": key, "label": str(anonymised.GENDER_LABELS[key])}
            for key in anonymised.GENDER_NAMES
        ],
        "tables": tables,
        "feedback": feedback,
        "snapshots": [
            snapshot_info(s)
            for s in AnonymisedSnapshot.objects.filter(table__in=tables).order_by(
                "table", "year", "period", "revision"
            )
        ],
    }


def revision_of(revision, snapshots):
    """The revision ``revision`` (``"latest"`` or a number) names among ``snapshots``, or 404."""
    if revision == "latest":
        found = anonymised.latest_revision(snapshots)
    elif anonymised.NUMBER_RE.fullmatch(revision):
        found = int(revision)
        if not snapshots.filter(revision=found).exists():
            found = None
    else:
        raise ValidationError({"revision": [_('Give "latest" or a revision number.')]})
    if found is None:
        raise Http404
    return found


@router.get("/tables/{name}", response=AnonymisedTable)
def read_table(request, name: str, year: str = "", quarter: str = "", revision: str = "latest"):
    """One table: the event tables of a ``year`` (its frozen quarters so far, and
    the year once complete), the member tables of a ``quarter`` (``2026-Q3``).

    ``revision`` (default ``latest``) selects a whole revision set, so that the
    quarters and the year column always come from the same one. A period
    without a snapshot is a 404.
    """
    if name not in TABLES:
        raise Http404
    TABLE_GUARDS[name](request)
    if name in MEMBER_TABLES:
        parsed = anonymised.Quarter.parse(quarter)
        if parsed is None:
            raise ValidationError({"quarter": [_("Give a quarter such as 2026-Q3.")]})
        period = parsed.label
        revision_set = anonymised.snapshots_of(MEMBER_TABLES, period=period)
    else:
        if not anonymised.YEAR_RE.fullmatch(year):
            raise ValidationError({"year": [_("Give a year such as 2026.")]})
        period = year
        revision_set = anonymised.snapshots_of(EVENT_TABLES, year=int(year))
    number = revision_of(revision, revision_set)
    snapshots = sorted(
        revision_set.filter(table=name, revision=number),
        key=lambda s: anonymised.column_order(s.period),
    )
    if not snapshots:
        raise Http404
    return {
        "table": name,
        "period": period,
        "revision": number,
        "reason": snapshots[0].reason,
        "measures": anonymised.measures(name),
        "snapshots": [snapshot_info(s) for s in snapshots],
        "cells": [cell for s in snapshots for cell in s.cells],
    }


@router.get("/feedback", response=AnonymisedFeedbackPage)
def read_feedback(request, limit: str = "50", offset: str = "0"):
    """Feedback, newest first, with e-mail addresses and phone numbers masked.

    Not anonymous: a note may name or describe its sender or others. Only the
    note's ID, text, date and status and the answers' text and date are given;
    resolved notes older than ``API_ANONYMISED_FEEDBACK_MONTHS`` are left out.
    """
    authorize(request, "feedback.view_feedback")
    if not anonymised.NUMBER_RE.fullmatch(limit) or not 1 <= int(limit) <= MAX_LIMIT:
        raise ValidationError(
            {"limit": [_("Give a limit from 1 to %(max)s.") % {"max": MAX_LIMIT}]}
        )
    if not anonymised.NUMBER_RE.fullmatch(offset):
        raise ValidationError({"offset": [_("Give an offset of 0 or more.")]})
    cutoff = timezone.now() - relativedelta(months=settings.API_ANONYMISED_FEEDBACK_MONTHS)
    notes = Feedback.objects.filter(Q(resolved_at__isnull=True) | Q(created__gte=cutoff))
    page = notes.order_by("-created", "-pk").prefetch_related("responses")[
        int(offset) : int(offset) + int(limit)
    ]
    return {
        "count": notes.count(),
        "items": [
            {
                "id": note.pk,
                "message": mask_contacts(note.message),
                "date": timezone.localdate(note.created),
                "status": "resolved" if note.is_resolved else "open",
                "responses": [
                    {
                        "message": mask_contacts(response.message),
                        "date": timezone.localdate(response.created),
                    }
                    for response in note.responses.all()
                ],
            }
            for note in page
        ],
    }
