import logging

from celery import shared_task
from django.conf import settings
from django.utils import timezone
from mailer import outbox
from mailer import templating

from . import dav
from .models import ExcursionInvitation
from .models import Freizeit
from .models import MemberWaitingList

logger = logging.getLogger(__name__)


@shared_task
def ask_for_waiting_confirmation():
    reminder_cutoff = timezone.now() - timezone.timedelta(
        days=settings.CONFIRMATION_REMINDER_FREQUENCY
    )
    cutoff = timezone.now() - timezone.timedelta(days=settings.WAITING_CONFIRMATION_FREQUENCY)
    no = 0
    # we ask all waiters for wait confirmation whose last confirmed waiting status is at least
    # settings.WAITING_CONFIRMATION_FREQUENCY days ago, who have not received a reminder
    # in the last settings.CONFIRMATION_REMINDER_FREQUENCY days and
    # who have yet received strictly less reminders then settings.MAX_REMINDER_COUNT.
    for waiter in MemberWaitingList.objects.filter(
        last_wait_confirmation__lte=cutoff,
        last_reminder__lte=reminder_cutoff,
        sent_reminders__lt=settings.MAX_REMINDER_COUNT,
    ):
        waiter.ask_for_wait_confirmation()
        no += 1
    return no


@shared_task(autoretry_for=(Exception,), retry_backoff=60, max_retries=3)
def send_crisis_intervention_list():
    """
    Send crisis intervention lists for all excursions that start on the current day and
    that have not been sent yet.

    One excursion failing must not cost the others their list, so failures are collected
    and only raised once every excursion has been attempted. Retrying is worthwhile
    because an excursion leaves the queryset as soon as it starts: a list that fails at
    night is not picked up by the next nightly run. The backoff spans minutes rather
    than seconds so that a short mail or broker outage is survived. Excursions that did
    go out are already marked as sent, so a retry only reattempts the ones that failed.
    """
    no = 0
    failed = []
    for excursion in Freizeit.to_send_crisis_intervention_list():
        try:
            excursion.send_crisis_intervention_list()
        except Exception:
            logger.exception(
                "Could not send the crisis intervention list for excursion %s.", excursion.code
            )
            failed.append(excursion.code)
        else:
            no += 1
    if failed:
        raise RuntimeError(
            "Could not send crisis intervention lists for: {}".format(", ".join(failed))
        )
    return no


@shared_task
def send_notification_crisis_intervention_list():
    """
    Send crisis intervention list notifiactions for all excursions that start on the next
    day and that have not been sent yet.
    """
    no = 0
    for excursion in Freizeit.to_notify_crisis_intervention_list():
        excursion.notify_leaders_crisis_intervention_list()
        no += 1
    return no


@shared_task
def send_dav_confirmation_digest():
    """Every morning at 07:00: mail the office the DAV membership numbers to confirm.

    Returns the number of members listed; see ``members.dav.send_digest``.
    """
    return dav.send_digest()


@shared_task
def send_excursion_invitations(invitation_ids, subject, body):
    """Mail the invitations ``invitation_ids`` of one excursion, each with its member's link.

    ``subject`` and ``body`` are the texts of a template of the kind
    ``excursion_invitation``. The mails go out from the default address with
    the excursion's leaders as ``Reply-To`` (D-R2), as a newsletter: members
    who opted out of it are left out (D-R1). Invitations revoked since they
    were queued are not mailed, and none is if registration has closed since
    (``accepts_answers``): the links would not work. Each invitation that was mailed records when.
    Returns the ``Outcome`` as a dict.
    """
    invitations = {
        invitation.member_id: invitation
        for invitation in ExcursionInvitation.objects.filter(pk__in=invitation_ids)
        .exclude(key="")
        .select_related("excursion", "excursion__registration_settings", "member")
    }
    if not invitations:
        return outbox.Outcome().as_dict()
    excursion = next(iter(invitations.values())).excursion
    registration = excursion.registration_settings
    if not registration.accepts_answers():
        logger.info(
            "Not sending %d invitations of excursion %s: registration is closed.",
            len(invitations),
            excursion.pk,
        )
        return outbox.Outcome().as_dict()
    deadline = registration.effective_deadline()
    context = templating.values_for("excursion", excursion)
    context["registration_deadline"] = timezone.localtime(deadline).strftime("%d.%m.%Y %H:%M")
    reply_to = [leader.email for leader in excursion.jugendleiter.all() if leader.email]
    mailed = []

    def values(member):
        mailed.append(invitations[member.pk].pk)
        return {"registration_link": invitations[member.pk].link()}

    outcome = outbox.send_personalised(
        outbox.Template(subject, body),
        [invitation.member for invitation in invitations.values()],
        context,
        kind=outbox.NEWSLETTER,
        sender=settings.DEFAULT_SENDING_MAIL,
        reply_to=reply_to,
        per_recipient=values,
    )
    if outcome.sent:
        ExcursionInvitation.objects.filter(pk__in=mailed).update(sent_at=timezone.now())
    return outcome.as_dict()


@shared_task
def clear_excursion_registration_keys():
    """Every night: clear the registration links of the excursions that are over.

    The links stop working at the deadline already; clearing the keys makes sure
    they never work again, even when the excursion's dates move. The invitations
    stay with their status. Returns the number of keys cleared.
    """
    return (
        ExcursionInvitation.objects.filter(excursion__end__lt=timezone.now())
        .exclude(key="")
        .update(key="")
    )


@shared_task
def take_anonymised_snapshots():
    """Take the anonymised snapshots that are due and delete expired ones (see ``members.anonymised``).

    Whether the feature is on is checked inside: while it is off, only expired
    snapshots are deleted.
    """
    from .anonymised import take_snapshots

    return len(take_snapshots())
