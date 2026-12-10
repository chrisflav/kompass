"""Reminding leaders of an excursion whose statement is missing.

An excursion is reminded about once it ended ``FINANCE_STATEMENT_REMINDER_DAYS``
days ago and still has no statement, or only one in preparation. The reminder
is repeated every as many days, at most ``FINANCE_STATEMENT_REMINDER_COUNT``
times, and what went out is kept in :class:`~finance.models.StatementReminder`.

Only excursions that ended within that many intervals are looked at at all:
the reminders an older one would have had are over, and turning the setting on
must not mail the leaders of every excursion that ever went without one.
Rejected excursions did not take place and are left out, as are excursions
without leaders, who would be the only ones to mail.
"""

from datetime import datetime
from datetime import time
from datetime import timedelta

from django.conf import settings
from django.db.models import F
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _
from mailer.mailutils import kompass_link
from members.models import Freizeit

from .models import Statement
from .models import StatementReminder


def _start_of(day):
    """The first moment of ``day``, in the section's time zone."""
    return timezone.make_aware(datetime.combine(day, time.min))


def excursions_to_remind(today=None):
    """The excursions whose leaders are due a reminder ``today``.

    Each is annotated with ``statement_pk``, the draft's primary key, or
    ``None`` if there is no statement yet.
    """
    days = int(settings.FINANCE_STATEMENT_REMINDER_DAYS or 0)
    count = int(settings.FINANCE_STATEMENT_REMINDER_COUNT or 0)
    if days <= 0 or count <= 0:
        return Freizeit.objects.none()
    today = today or timezone.localdate()
    return (
        Freizeit.objects.filter(
            # ended at least ``days`` days ago ...
            end__lt=_start_of(today - timedelta(days=days - 1)),
            # ... but not so long ago that all its reminders are over
            end__gte=_start_of(today - timedelta(days=days * count)),
            jugendleiter__isnull=False,
        )
        .filter(Q(statement__isnull=True) | Q(statement__status=Statement.UNSUBMITTED))
        .exclude(approved=False)
        .exclude(statement_reminder__count__gte=count)
        .exclude(statement_reminder__last_sent__gt=today - timedelta(days=days))
        .annotate(statement_pk=F("statement__pk"))
        .prefetch_related("jugendleiter")
        .distinct()
        .order_by("end", "pk")
    )


def statement_link(excursion):
    """Where the leaders create the statement, or finish and submit the draft."""
    if excursion.statement_pk is None:
        return kompass_link(
            f"/finance/statements/new?excursion={excursion.pk}",
            "admin:members_freizeit_change",
            excursion.pk,
        )
    return kompass_link(
        f"/finance/statements/{excursion.statement_pk}/edit",
        "admin:finance_statement_change",
        excursion.statement_pk,
    )


def remind_leaders(excursion, today=None):
    """Mail each leader of ``excursion`` and record the reminder."""
    today = today or timezone.localdate()
    if excursion.statement_pk is None:
        status = _("There is no statement for it yet.")
    else:
        status = _("Its statement is still in preparation and has not been submitted yet.")
    start = timezone.localtime(excursion.date).date()
    end = timezone.localtime(excursion.end).date()
    time_period = start.strftime("%d.%m.%Y")
    if end != start:
        time_period += " - " + end.strftime("%d.%m.%Y")
    link = statement_link(excursion)
    for leader in excursion.jugendleiter.all():
        leader.send_mail(
            _("Statement for %(excursion)s missing") % {"excursion": excursion.name},
            settings.STATEMENT_REMINDER_TEXT.format(
                name=leader.prename,
                excursion=excursion.name,
                time_period=time_period,
                end=end.strftime("%d.%m.%Y"),
                status=status,
                link=link,
                finance_mail=settings.SEKTION_FINANCE_MAIL,
            ),
        )
    reminder, _created = StatementReminder.objects.get_or_create(excursion=excursion)
    reminder.count += 1
    reminder.last_sent = today
    reminder.save(update_fields=["count", "last_sent"])


def send_statement_reminders(today=None):
    """Remind the leaders of every excursion due a reminder; return how many."""
    today = today or timezone.localdate()
    sent = 0
    for excursion in excursions_to_remind(today):
        remind_leaders(excursion, today)
        sent += 1
    return sent
