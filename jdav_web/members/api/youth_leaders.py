"""Search youth leaders by qualification and contact them (GitHub issue #105).

Everything here is gated by ``members.may_see_qualities``, the permission the
admin view of PR #281 required. That permission is about qualifications, not
about the members' records: a result names the member by
:class:`~members.api.schemas.MemberRef` only and lists their groups and passed
trainings, never contact data. The contact endpoint sends the mail on the
caller's behalf, so the address stays on the server.

``/youth-leaders/options`` is the exception: the leader choices of the group,
excursion and Klettertreff forms, gated like those forms.
"""

import datetime

from contrib.api.perms import authorize
from contrib.api.perms import authorize_any
from django.core.exceptions import ValidationError
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _
from mailer.mailutils import SENT
from members.models import ActivityCategory
from members.models import Member
from members.models import MemberTraining
from members.models import TrainingCategory
from ninja import Query
from ninja import Router
from ninja import Schema

from .schemas import MemberRef
from .validation import youth_leaders

router = Router()

PERMISSION = "members.may_see_qualities"

SUBJECT_MAX_LENGTH = 200


class QualificationCategoryRef(Schema):
    id: int
    name: str


class YouthLeaderSearchOptionsOut(Schema):
    """The choices of the search filters."""

    training_categories: list[QualificationCategoryRef]
    activity_categories: list[QualificationCategoryRef]


class YouthLeaderQualificationOut(Schema):
    """A passed training of a youth leader."""

    title: str
    date: datetime.date | None = None
    category: str
    activities: list[str]


class YouthLeaderOut(Schema):
    member: MemberRef
    groups: list[str]
    trainings: list[YouthLeaderQualificationOut]


class YouthLeaderContactDraftOut(Schema):
    """The prefilled mail to a youth leader, to be edited before sending."""

    recipient: MemberRef
    subject: str
    content: str


class YouthLeaderContactIn(Schema):
    subject: str
    content: str


def _youth_leaders():
    """Confirmed members who lead at least one group."""
    return Member.objects.filter(leited_groups__isnull=False).distinct()


def _leader_out(member):
    return {
        "member": member,
        "groups": [group.name for group in member.leited_groups.all()],
        "trainings": [
            {
                "title": training.title,
                "date": training.date,
                "category": training.category.name,
                "activities": [activity.name for activity in training.activity.all()],
            }
            for training in member.passed_trainings
        ],
    }


# The global permissions whose admin forms offered the youth leaders as choices
# for a record's leaders: groups, excursions and Klettertreffs.
LEADER_CHOICE_PERMISSIONS = (
    "members.add_group",
    "members.change_group",
    "members.add_global_freizeit",
    "members.change_global_freizeit",
    "members.add_klettertreff",
    "members.change_klettertreff",
)


@router.get("/youth-leaders/options", response=list[MemberRef])
def youth_leader_options(request):
    """The members that may be chosen as leaders (``YOUTH_LEADER_GROUP``).

    The admin forms of groups, excursions and Klettertreffs offered exactly
    these as leaders, so whoever could open one of them may list them: the
    holders of an add or change permission of those models, and the leaders of
    an excursion (or of a group, which leads its excursions), who may change it.
    Names only (:class:`MemberRef`).
    """
    member = getattr(request.user, "member", None)
    leads = member is not None and (member.leited_groups.exists() or member.freizeit_set.exists())
    if not leads:
        authorize_any(request, *LEADER_CHOICE_PERMISSIONS)
    return youth_leaders().order_by("lastname", "prename")


@router.get("/youth-leaders/search-options", response=YouthLeaderSearchOptionsOut)
def youth_leader_search_options(request):
    """The training and activity categories to filter by.

    Served under the search permission: the category list endpoints need the
    categories' own view permissions, which a user who may only search lacks.
    """
    authorize(request, PERMISSION)
    return {
        "training_categories": TrainingCategory.objects.order_by("name"),
        "activity_categories": ActivityCategory.objects.order_by("name"),
    }


@router.get("/youth-leaders/search", response=list[YouthLeaderOut])
def search_youth_leaders(
    request,
    training_category: list[int] = Query([]),
    activity_category: list[int] = Query([]),
):
    """Youth leaders with a passed training of the given categories.

    Only trainings marked as passed count. Several values of one filter match
    any of them; both filters together must each be met, not necessarily by
    the same training. Without filters, every youth leader is listed.
    """
    authorize(request, PERMISSION)
    queryset = _youth_leaders()
    if training_category:
        queryset = queryset.filter(
            pk__in=MemberTraining.objects.filter(
                passed=True, category__in=training_category
            ).values("member")
        )
    if activity_category:
        queryset = queryset.filter(
            pk__in=MemberTraining.objects.filter(
                passed=True, activity__in=activity_category
            ).values("member")
        )
    queryset = queryset.order_by("lastname", "prename").prefetch_related(
        "leited_groups",
        Prefetch(
            "traininigs",
            queryset=MemberTraining.objects.filter(passed=True)
            .select_related("category")
            .prefetch_related("activity")
            .order_by("-date"),
            to_attr="passed_trainings",
        ),
    )
    return [_leader_out(member) for member in queryset]


def _sender(request):
    """The name and address the mail goes out on behalf of."""
    member = getattr(request.user, "member", None)
    if member is not None:
        return member.name, member.email
    user = request.user
    return user.get_full_name() or user.username, user.email


def _draft(recipient, sender_name, training_category, activity_category):
    qualifications = list(
        TrainingCategory.objects.filter(pk__in=training_category)
        .order_by("name")
        .values_list("name", flat=True)
    ) + list(
        ActivityCategory.objects.filter(pk__in=activity_category)
        .order_by("name")
        .values_list("name", flat=True)
    )
    if qualifications:
        content = _(
            "Hello {name},\n\n"
            "I am looking for a youth leader with the following qualifications for an "
            "upcoming activity and came across your profile: {qualifications}.\n\n"
            "Could you please let me know if you would be available and interested?\n\n"
            "Best regards,\n{sender}"
        ).format(
            name=recipient.prename,
            sender=sender_name,
            qualifications=", ".join(qualifications),
        )
    else:
        content = _(
            "Hello {name},\n\n"
            "I am looking for a youth leader with suitable qualifications for an upcoming "
            "activity and came across your profile.\n\n"
            "Could you please let me know if you would be available and interested?\n\n"
            "Best regards,\n{sender}"
        ).format(name=recipient.prename, sender=sender_name)
    return {
        "recipient": recipient,
        "subject": _("Inquiry: youth leader with relevant qualifications"),
        "content": content,
    }


@router.get("/youth-leaders/{member_id}/contact", response=YouthLeaderContactDraftOut)
def youth_leader_contact_draft(
    request,
    member_id: int,
    training_category: list[int] = Query([]),
    activity_category: list[int] = Query([]),
):
    """The prefilled mail to a youth leader, naming the searched qualifications."""
    authorize(request, PERMISSION)
    recipient = get_object_or_404(_youth_leaders(), pk=member_id)
    sender_name, _sender_email = _sender(request)
    return _draft(recipient, sender_name, training_category, activity_category)


@router.post("/youth-leaders/{member_id}/contact", response={204: None})
def contact_youth_leader(request, member_id: int, payload: YouthLeaderContactIn):
    """Mail a youth leader, with the caller as reply-to and in CC.

    Only youth leaders can be contacted this way: the permission is about
    finding them, not a way to mail any member.
    """
    authorize(request, PERMISSION)
    recipient = get_object_or_404(_youth_leaders(), pk=member_id)
    subject = payload.subject.strip()
    content = payload.content.strip()
    errors = {}
    if not subject:
        errors["subject"] = [_("Please enter a subject.")]
    elif len(subject) > SUBJECT_MAX_LENGTH:
        errors["subject"] = [
            _("The subject is limited to %(limit)s characters.") % {"limit": SUBJECT_MAX_LENGTH}
        ]
    if not content:
        errors["content"] = [_("Please enter a message.")]
    if errors:
        raise ValidationError(errors)
    _sender_name, sender_email = _sender(request)
    # The youth leader answers the caller, not the shared sending mailbox: an
    # account without an address could never receive that answer.
    if not sender_email:
        raise ValidationError(
            _("Your account has no email address, so the youth leader could not answer you.")
        )
    if recipient.send_mail(subject, content, cc=[sender_email], reply_to=[sender_email]) != SENT:
        raise ValidationError(_("The email could not be sent. Please try again later."))
    return 204, None
