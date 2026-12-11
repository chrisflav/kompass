"""The registry of domain events: things that happen beyond a plain write.

Code records one with :func:`audit.event`, naming it by its key here. An
unknown name is an error, so that the log only ever holds events listed (and
explained) in this registry and the documentation.
"""

from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _


@dataclass(frozen=True)
class Event:
    name: str
    label: str


EVENTS = {
    event.name: event
    for event in [
        # Members: echo (the yearly check of a member's data).
        Event("member.echo_requested", _("Echo requested")),
        Event("member.echo_answered", _("Echo answered")),
        Event("member.echo_failed", _("Echo failed")),
        # Registration and confirmation of members.
        Event("member.registration_submitted", _("Registration submitted")),
        Event("member.email_confirmed", _("Email address confirmed")),
        Event("member.confirmed", _("Registration confirmed")),
        Event("member.unconfirmed", _("Registration unconfirmed")),
        Event("member.demoted_to_waiter", _("Registration moved to the waiting list")),
        Event("member.unsubscribed", _("Unsubscribed from emails")),
        Event("member.password_reset_requested", _("Password reset requested")),
        Event("member.account_invited", _("Invited to create an account")),
        Event("member.dav_confirmation_requested", _("DAV membership confirmation requested")),
        Event("member.dav_membership_confirmed", _("DAV membership confirmed")),
        Event("member.dav_membership_unconfirmed", _("DAV membership confirmation taken back")),
        # Waiting list and invitations.
        Event("waiter.registered", _("Registered for the waiting list")),
        Event("waiter.wait_confirmation_requested", _("Asked to confirm waiting")),
        Event("waiter.wait_confirmed", _("Confirmed still waiting")),
        Event("waiter.unregistered", _("Left the waiting list")),
        Event("invitation.sent", _("Invitation sent")),
        Event("invitation.accepted", _("Invitation accepted")),
        Event("invitation.rejected", _("Invitation rejected")),
        # Registration for excursions by a personal link.
        Event("excursion.invitations_sent", _("Invitations to the excursion sent")),
        Event("excursion.registered", _("Registered for the excursion")),
        Event("excursion.registration_declined", _("Declined the excursion")),
        Event("excursion.registration_withdrawn", _("Withdrew from the excursion")),
        # Accounts and authentication.
        Event("auth.login", _("Signed in")),
        Event("auth.logout", _("Signed out")),
        Event("auth.login_failed", _("Sign-in failed")),
        Event("auth.password_reset_done", _("Password set")),
        Event("auth.password_changed", _("Password changed")),
        Event("auth.two_factor_added", _("Second factor added")),
        Event("auth.two_factor_removed", _("Second factor removed")),
        Event("auth.two_factor_reset", _("Second factors reset")),
        Event("auth.token_created", _("Access token created")),
        Event("auth.token_revoked", _("Access token revoked")),
        Event("auth.oauth_authorized", _("Application authorised")),
        Event("auth.oauth_token_issued", _("Application signed in")),
        Event("auth.groups_changed", _("Groups changed")),
        Event("auth.permissions_changed", _("Permissions changed")),
        # Mail.
        Event("message.sent", _("Message sent")),
        Event("delivery.suspended", _("Delivery suspended")),
        Event("delivery.reactivated", _("Delivery reactivated")),
        # Notifications: one per dispatch of a rule, with counts only.
        Event("notification.sent", _("Notification sent")),
        Event("notification.opted_out", _("Notification opted out of")),
        Event("notification.opted_in", _("Notification opted into again")),
        # Finance.
        Event("statement.submitted", _("Statement submitted")),
        Event("statement.approved", _("Statement signed")),
        Event("statement.confirmed", _("Statement confirmed and paid out")),
        Event("statement.rejected", _("Statement rejected")),
        Event("statement.unconfirmed", _("Statement confirmation undone")),
        # Documents.
        Event("export.downloaded", _("Export downloaded")),
        # Security.
        Event("access.denied", _("Access denied")),
    ]
}


def get(name):
    """The event called ``name``; a ``ValueError`` for one not in the registry."""
    try:
        return EVENTS[name]
    except KeyError:
        raise ValueError(f"Unknown audit event {name!r}; add it to audit.events.EVENTS.") from None
