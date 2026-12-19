import uuid

import audit
from contrib.models import CommonModel
from contrib.rules import has_global_perm
from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from mailer.mailutils import get_invitation_confirm_link
from mailer.mailutils import get_invitation_reject_link
from mailer.mailutils import get_leave_waitinglist_link
from mailer.mailutils import get_registration_link
from mailer.mailutils import get_wait_confirmation_link
from members.rules import is_leader_of_relevant_invitation

from .base import gen_key
from .base import Person
from .invitation import InvitationToGroup


class MemberWaitingList(Person):
    """A participant on the waiting list"""

    WAITING_CONFIRMATION_SUCCESS = 0
    WAITING_CONFIRMATION_INVALID = 1
    WAITING_CONFIRMATION_EXPIRED = 1
    WAITING_CONFIRMED = 2

    application_text = models.TextField(
        _("Do you want to tell us something else?"), default="", blank=True
    )
    application_date = models.DateTimeField(
        verbose_name=_("application date"), default=timezone.now
    )

    last_wait_confirmation = models.DateField(
        default=timezone.now, verbose_name=_("Last wait confirmation")
    )
    wait_confirmation_key = models.CharField(max_length=32, default="", db_index=True)
    wait_confirmation_key_expire = models.DateTimeField(default=timezone.now)

    leave_key = models.CharField(max_length=32, default="", db_index=True)

    last_reminder = models.DateTimeField(default=timezone.now, verbose_name=_("Last reminder"))
    sent_reminders = models.IntegerField(default=0, verbose_name=_("Missed reminders"))

    class Meta(CommonModel.Meta):
        verbose_name = _("Waiter")
        verbose_name_plural = _("Waiters")
        permissions = (("may_manage_waiting_list", "Can view and manage the waiting list."),)
        rules_permissions = {
            "add_obj": has_global_perm("members.add_global_memberwaitinglist"),
            "view_obj": has_global_perm("members.view_global_memberwaitinglist")
            | is_leader_of_relevant_invitation,
            "change_obj": has_global_perm("members.change_global_memberwaitinglist"),
            "delete_obj": has_global_perm("members.delete_global_memberwaitinglist"),
        }

    def latest_invitation(self):
        # Picked in Python, so a list that prefetched the invitations asks
        # nothing more per row.
        return max(self.invitationtogroup_set.all(), key=lambda inv: inv.pk, default=None)

    def latest_group_invitation(self):
        gi = self.latest_invitation()
        if gi:
            return "{group}: {status}".format(group=gi.group.name, status=gi.status())
        else:
            return "-"

    latest_group_invitation.short_description = _("Latest group invitation")

    def waiting_confirmed(self):
        """Returns if the persons waiting status is considered to be confirmed."""
        if self.sent_reminders > 0:
            # there was sent at least one wait confirmation request
            if timezone.now() < self.wait_confirmation_key_expire:
                # the request has not expired yet
                return None
            else:
                # we sent a request that has expired
                return False
        else:
            # if there exist no pending or expired reminders, the waiter remains confirmed
            return True

    waiting_confirmed.admin_order_field = "last_wait_confirmation"
    waiting_confirmed.boolean = True
    waiting_confirmed.short_description = _("Waiting status confirmed")

    def ask_for_wait_confirmation(self):
        """Sends an email to the person asking them to confirm their intention to wait."""
        self.last_reminder = timezone.now()
        self.sent_reminders += 1
        self.leave_key = gen_key()
        self.save()
        self.send_mail(
            _("Waiting confirmation needed"),
            settings.WAIT_CONFIRMATION_TEXT.format(
                name=self.prename,
                link=get_wait_confirmation_link(self),
                leave_link=get_leave_waitinglist_link(self.leave_key),
                reminder=self.sent_reminders,
                max_reminder_count=settings.MAX_REMINDER_COUNT,
            ),
        )
        audit.event("waiter.wait_confirmation_requested", obj=self, reminder=self.sent_reminders)

    def confirm_waiting(self, key):
        # if a wrong key is supplied, we return invalid
        if not self.wait_confirmation_key == key:
            return self.WAITING_CONFIRMATION_INVALID

        # if the current wait confirmation key is not expired, return sucess
        if timezone.now() < self.wait_confirmation_key_expire:
            self.last_wait_confirmation = timezone.now()
            self.wait_confirmation_key_expire = timezone.now()
            self.sent_reminders = 0
            self.leave_key = ""
            self.save()
            audit.event("waiter.wait_confirmed", obj=self)
            return self.WAITING_CONFIRMATION_SUCCESS

        # if the waiting is already confirmed, return success
        # this might happen if both parents and member mail are used for communication
        if self.waiting_confirmed():
            return self.WAITING_CONFIRMED

        # otherwise the link is too old and the person was not confirmed in time
        return self.WAITING_CONFIRMATION_EXPIRED

    def generate_wait_confirmation_key(self):
        self.wait_confirmation_key = uuid.uuid4().hex
        self.wait_confirmation_key_expire = timezone.now() + timezone.timedelta(
            days=settings.GRACE_PERIOD_WAITING_CONFIRMATION
        )
        self.save()
        return self.wait_confirmation_key

    def invite_to_group(self, group, text_template=None, creator=None):
        """
        Invite waiter to given group. Stores a new group invitation
        and sends a personalized e-mail based on the passed template.
        """
        self.invited_for_group = group
        self.save()
        if not text_template:
            text_template = group.get_invitation_text_template()
        invitation = InvitationToGroup(group=group, waiter=self, created_by=creator)
        invitation.save()
        self.send_mail(
            _("Invitation to trial group meeting"),
            text_template.format(
                name=self.prename,
                link=get_registration_link(invitation.key),
                invitation_reject_link=get_invitation_reject_link(invitation.key),
                invitation_confirm_link=get_invitation_confirm_link(invitation.key),
            ),
            # A group without a contact email is invited without CC.
            cc=group.contact_email.email if group.contact_email else None,
        )
        audit.event("invitation.sent", obj=invitation, waiter=self.pk, group=group.pk)

    def open_invitations(self):
        """The invitations to groups that can still be answered: not rejected, not expired."""
        return [
            invitation
            for invitation in self.invitationtogroup_set.filter(rejected=False).order_by("pk")
            if not invitation.is_expired()
        ]

    def leave(self, invitation=None):
        """Leave the waiting list on one's own, from the leave link or from ``invitation``.

        The youth leaders and the inviter of every group with an open invitation,
        and of ``invitation``'s group, learn of it before the waiter, and with
        them their invitations, are deleted.
        """
        invitations = {each.pk: each for each in self.open_invitations()}
        if invitation is not None:
            invitations.setdefault(invitation.pk, invitation)
        for each in invitations.values():
            each.notify_left_waitinglist()
        self.unregister()

    def unregister(self):
        """Delete the waiter and inform them about the deletion via email."""
        self.send_mail(
            _("Unregistered from waiting list"),
            settings.LEAVE_WAITINGLIST_TEXT.format(name=self.prename),
        )
        audit.event("waiter.unregistered", obj=self)
        self.delete()

    def confirm_mail(self, key):
        ret = super().confirm_mail(key)
        if ret:
            self.send_mail(
                _("Successfully registered for the waitinglist"),
                settings.JOIN_WAITINGLIST_CONFIRMATION_TEXT.format(name=self.prename),
            )
        return ret
