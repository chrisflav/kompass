from datetime import timedelta

import audit
from django.db.models import Count
from django.db.models import IntegerField
from django.db.models import OuterRef
from django.db.models import Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone

from .activity import ActivityCategory
from .anonymised import AnonymisedSnapshot
from .anonymised import AnonymisedSnapshotLock
from .base import Contact
from .base import ContactWithPhoneNumber
from .base import gen_key
from .base import is_blank_key
from .base import Person
from .constants import AUSBILDUNGS_TOUR
from .constants import DIVERSE
from .constants import FAHRGEMEINSCHAFT_ANREISE
from .constants import FEMALE
from .constants import FUEHRUNGS_TOUR
from .constants import GEMEINSCHAFTS_TOUR
from .constants import MALE
from .constants import MUSKELKRAFT_ANREISE
from .constants import OEFFENTLICHE_ANREISE
from .constants import WEEKDAYS
from .emergency_contact import EmergencyContact
from .excursion import Freizeit
from .excursion_registration import ExcursionInvitation
from .excursion_registration import ExcursionRegistrationSettings
from .group import Group
from .invitation import InvitationToGroup
from .klettertreff import Klettertreff
from .klettertreff import KlettertreffAttendee
from .ljp import Intervention
from .ljp import LJPProposal
from .member import Member
from .member import MemberManager
from .member_document import MemberDocument
from .member_note_list import MemberNoteList
from .member_on_list import NewMemberOnList
from .member_unconfirmed import MemberUnconfirmedManager
from .member_unconfirmed import MemberUnconfirmedProxy
from .permission import PermissionGroup
from .permission import PermissionMember
from .registration import RegistrationPassword
from .training import MemberTraining
from .training import TrainingCategory
from .waiting_list import MemberWaitingList

__all__ = [
    "ActivityCategory",
    "AnonymisedSnapshot",
    "AnonymisedSnapshotLock",
    "Group",
    "Member",
    "MemberManager",
    "MemberDocument",
    "Contact",
    "ContactWithPhoneNumber",
    "Person",
    "EmergencyContact",
    "MemberUnconfirmedProxy",
    "MemberUnconfirmedManager",
    "InvitationToGroup",
    "MemberWaitingList",
    "NewMemberOnList",
    "Freizeit",
    "ExcursionInvitation",
    "ExcursionRegistrationSettings",
    "MemberNoteList",
    "Klettertreff",
    "KlettertreffAttendee",
    "RegistrationPassword",
    "LJPProposal",
    "Intervention",
    "PermissionMember",
    "PermissionGroup",
    "TrainingCategory",
    "MemberTraining",
    "gen_key",
    "GEMEINSCHAFTS_TOUR",
    "MUSKELKRAFT_ANREISE",
    "MALE",
    "FUEHRUNGS_TOUR",
    "OEFFENTLICHE_ANREISE",
    "FEMALE",
    "AUSBILDUNGS_TOUR",
    "FAHRGEMEINSCHAFT_ANREISE",
    "DIVERSE",
    "WEEKDAYS",
]


def annotate_activity_score(queryset):
    """Annotate ``_activity_score``: the activities of the last year, excursions counting three.

    One annotation over four subqueries. Each named annotation an expression
    refers to is inlined into the SQL again, so the score is not built from
    intermediate annotations: that repeated the four subqueries five times over.
    """
    one_year_ago = timezone.now() - timedelta(days=365)

    def count(queryset, member):
        return Coalesce(
            Subquery(
                queryset.values(member).annotate(cnt=Count("pk", distinct=True)).values("cnt"),
                output_field=IntegerField(),
            ),
            0,
        )

    return queryset.annotate(
        _activity_score=(
            count(
                KlettertreffAttendee.objects.filter(
                    member=OuterRef("pk"), klettertreff__date__gte=one_year_ago
                ),
                "member",
            )
            + 3
            * count(
                Freizeit.objects.filter(
                    membersonlist__member=OuterRef("pk"), date__gte=one_year_ago
                ),
                "membersonlist__member",
            )
            + count(
                Klettertreff.objects.filter(jugendleiter=OuterRef("pk"), date__gte=one_year_ago),
                "jugendleiter",
            )
            + 3
            * count(
                Freizeit.objects.filter(jugendleiter=OuterRef("pk"), date__gte=one_year_ago),
                "jugendleiter",
            )
        )
    )


def confirm_mail_by_key(key):
    if is_blank_key(key):
        return None
    matching_unconfirmed = MemberUnconfirmedProxy.objects.filter(
        confirm_mail_key=key
    ) | MemberUnconfirmedProxy.objects.filter(confirm_alternative_mail_key=key)
    matching_waiter = MemberWaitingList.objects.filter(confirm_mail_key=key)
    matching_emergency_contact = EmergencyContact.objects.filter(confirm_mail_key=key)
    matches = list(matching_unconfirmed) + list(matching_waiter) + list(matching_emergency_contact)
    # if not exactly one match, return None. The case > 1 match should not occur!
    if len(matches) != 1:
        return None
    person = matches[0]
    email = person.confirm_mail(key)
    audit.event("member.email_confirmed", obj=person)
    return person, email
