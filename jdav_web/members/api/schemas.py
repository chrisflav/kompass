"""Read schemas for the members API.

The list vs view distinction of the permission model is honored
structurally: list endpoints return the brief identity representation (what
"listing" exposes), while full detail is only served by retrieve endpoints that
are gated on ``view_obj_<model>``.
"""

from datetime import date as Date
from datetime import datetime
from datetime import time
from typing import Any
from typing import Literal

from access.api.schemas import GRANTS_DESCRIPTION
from access.api.schemas import GrantsOut
from access.api.schemas import LeadsOut
from contrib.api.field_permissions import field_permission
from contrib.api.resolvers import attr
from contrib.api.resolvers import display
from contrib.api.resolvers import flags_of
from contrib.api.resolvers import gated
from contrib.api.resolvers import ids
from contrib.api.resolvers import names
from contrib.api.resolvers import optional_text
from contrib.api.resolvers import patch_of
from contrib.api.resolvers import text
from django.db.models import Prefetch
from members.models import ActivityCategory
from members.models import annotate_activity_score
from members.models import Freizeit
from members.models import Group
from members.models import InvitationToGroup
from members.models import Klettertreff
from members.models import KlettertreffAttendee
from members.models import Member
from members.models import MemberNoteList
from members.models import MemberTraining
from members.models import MemberWaitingList
from members.models import NewMemberOnList
from members.models import TrainingCategory
from ninja import Field
from ninja import ModelSchema
from ninja import Schema
from pydantic import StrictBool

from . import guards
from .capabilities import Capabilities


class ConflictOut(Schema):
    """A refusal written for the user, e.g. deleting the youth leader group."""

    detail: str


class HiddenFields(Schema):
    """The fields this deployment hides, per model (``[fields] <model>_exclude``).

    The SPA leaves them out of its forms, detail pages and list columns; the
    API still sends and accepts them.
    """

    member: list[str] = []
    excursion: list[str] = []
    group: list[str] = []


class MeOut(Schema):
    """The authenticated user's own identity.

    Drives the SPA's top bar (name → profile link) and the personal ("Meine …")
    views. ``member_id`` is null for accounts without a linked ``Member``; the
    frontend then falls back to the username for display and hides the personal
    section.
    """

    user_id: int
    username: str
    name: str
    member_id: int | None = None
    is_staff: bool = False
    is_superuser: bool = False
    # Every global permission codename the caller holds ("app.codename"). The
    # SPA uses these to hide actions it knows will be refused, the way the admin
    # hid buttons the user had no permission for. Object-level rules still
    # decide per row, and the backend re-checks everything.
    permissions: list[str] = []
    # What the caller may do beyond single objects, each answered by the
    # endpoint's own guard (navigation entries and "new" buttons).
    capabilities: Capabilities
    grants: GrantsOut = Field(default_factory=dict, description=GRANTS_DESCRIPTION)
    leads: LeadsOut = Field(
        default_factory=LeadsOut,
        description="The groups and excursions the scopes `led_groups` and "
        "`led_excursions` of `grants` reach: those the caller's member leads today.",
    )
    hidden_fields: HiddenFields = HiddenFields()


#: The models whose gated fields the schemas below look up in
#: ``contrib.api.field_permissions``.
MEMBER = "members.member"
EXCURSION = "members.freizeit"
#: The validity of the certificate is hidden along with its date.
GOOD_CONDUCT = field_permission(MEMBER, "good_conduct_certificate_presented_date")
AUTH_USER = field_permission(MEMBER, "user")


def age_of(obj) -> int | None:
    """A person's age today, ``None`` without a birth date."""
    return obj.age() if obj.birth_date else None


class GroupBrief(Schema):
    id: int
    name: str


class MemberRef(Schema):
    """Identity representation of a member named inside another object.

    Deliberately not :class:`MemberBrief`, which carries birth date, email,
    phone number and comments: a group listing has no business shipping those
    about every youth leader. Callers that need the full record fetch the
    member itself, where the object permissions apply.
    """

    id: int
    name: str


class MemberBrief(ModelSchema):
    # Declared explicitly so the response contract types it as a required
    # non-null int (ModelSchema would otherwise mark the AutoField optional).
    id: int
    name: str
    # Underlying values behind the admin ``list_display`` columns (the admin
    # renders these as mailto/tel links and joined group names; the API exposes
    # the raw values so the SPA can search / filter / sort client-side).
    age: int | None = None
    groups: list[str] = []
    activity_score: int | None = None
    permissions: guards.MemberRowPermissions

    class Meta:
        model = Member
        # ``confirmed`` lets the frontend distinguish unconfirmed registrations
        # from confirmed members in the plain listing. The remaining fields back
        # the admin list columns (birth date, email, phone, echoed, comments).
        fields = [
            "prename",
            "lastname",
            "confirmed",
            "birth_date",
            "email",
            "phone_number",
            "echoed",
            "comments",
        ]

    resolve_age = staticmethod(age_of)
    resolve_groups = names("group")
    resolve_activity_score = staticmethod(lambda obj: getattr(obj, "_activity_score", None))
    resolve_permissions = flags_of(guards.member_row_permissions, guards.MemberRowPermissions)


class AuthUserBrief(Schema):
    """One login account, for the member change view's "Nutzer" picker.

    The admin renders ``Member.user`` as a plain select over every ``User``, so
    the list is unfiltered here too. ``taken`` flags an account that is already
    linked — the relation is one-to-one, so picking such an account fails on
    uniqueness, and saying so in the option beats letting the user find out from
    a 422.

    It is deliberately a flag rather than the member's name: naming them would
    disclose identities ``Member.may_view`` refuses this caller. See
    :func:`members.api.router.list_auth_users`.
    """

    id: int
    username: str
    taken: bool = False


class MemberOut(ModelSchema):
    id: int
    name: str
    age: int | None = None
    gender_str: str
    place: str
    address: str
    iban_valid: bool
    groups: list[GroupBrief]
    # Choice display / computed / relational values covering the remaining admin
    # change-view fields (Skills / Others / Organizational fieldsets).
    gender_display: str
    activity_score: int | None = None
    registration_form: str | None = None
    image: str | None = None
    # The admin's ``field_view_permissions`` (MemberAdmin and
    # MemberUnconfirmedAdmin): without the permission these are null, the way
    # the admin left them out of the change form.
    # members.may_set_auth_user:
    user_id: int | None = None
    user_display: str | None = None
    # members.may_change_organizationals (the validity shares the certificate
    # date's fieldset row, which the admin hid as a whole):
    good_conduct_certificate_presented_date: Date | None = None
    good_conduct_certificate_valid: bool | None = None
    has_key: bool | None = None
    has_free_ticket_gym: bool | None = None
    skills: dict[str, int] = {}
    activities: list["ExcursionBrief"] = []
    permissions: guards.MemberPermissions

    class Meta:
        model = Member
        fields = [
            "prename",
            "lastname",
            "email",
            "alternative_email",
            "birth_date",
            "gender",
            "phone_number",
            "street",
            "plz",
            "town",
            "address_extra",
            "country",
            "dav_badge_no",
            "dav_badge_confirmed_date",
            "dav_other_section",
            "ticket_no",
            "iban",
            "join_date",
            "leave_date",
            "swimming_badge",
            "climbing_badge",
            "alpine_experience",
            "allergies",
            "medication",
            "tetanus_vaccination",
            "may_cancel_appointment_independently",
            "legal_guardians",
            "comments",
            "echoed",
            "photos_may_be_taken",
            "gets_newsletter",
            "active",
            "confirmed",
            "confirmed_mail",
            "confirmed_alternative_mail",
            "created",
        ]

    resolve_age = staticmethod(age_of)
    resolve_groups = attr("group")
    resolve_gender_display = display("gender")
    resolve_good_conduct_certificate_presented_date = gated(
        GOOD_CONDUCT, "good_conduct_certificate_presented_date"
    )
    resolve_good_conduct_certificate_valid = gated(GOOD_CONDUCT, "good_conduct_certificate_valid")
    resolve_has_key = gated(field_permission(MEMBER, "has_key"), "has_key")
    resolve_has_free_ticket_gym = gated(
        field_permission(MEMBER, "has_free_ticket_gym"), "has_free_ticket_gym"
    )

    @staticmethod
    def resolve_activity_score(obj) -> int | None:
        score = getattr(obj, "_activity_score", None)
        if score is not None:
            return score
        annotated = annotate_activity_score(Member.objects.filter(pk=obj.pk)).first()
        return getattr(annotated, "_activity_score", None)

    resolve_user_id = gated(AUTH_USER, "user_id")
    resolve_user_display = gated(AUTH_USER, "user.username")
    resolve_skills = attr("get_skills")

    @staticmethod
    def resolve_activities(obj):
        # Load what ExcursionBrief resolves for every excursion in bulk.
        return obj.get_activities().prefetch_related(
            "groups", prefetch_excursion_leaders(), "membersonlist"
        )

    resolve_permissions = flags_of(guards.member_permissions, guards.MemberPermissions)


class GroupOut(ModelSchema):
    id: int
    weekday_display: str
    time_info: str
    age_info: str
    leiters: list[MemberRef]
    contact_email_display: str | None = None
    has_registration_password: bool = False
    # Prefill for the waiting-list invite dialog's editable text (the admin form's
    # initial value).
    invitation_text_template: str = ""
    # The invite dialog's warning for a group without contact email; the same
    # text the invite endpoint refuses with.
    missing_contact_email_warning: str | None = None
    permissions: guards.GroupPermissions

    class Meta:
        model = Group
        fields = [
            "name",
            "description",
            "show_website",
            "year_from",
            "year_to",
            "weekday",
            "start_time",
            "end_time",
            "contact_email",
            "show_website_year",
            "show_website_weekday",
            "show_website_time",
            "show_website_contact_email",
            "show_website_registration",
        ]

    resolve_contact_email_display = optional_text("contact_email")
    resolve_invitation_text_template = attr("get_invitation_text_template")
    resolve_missing_contact_email_warning = optional_text("missing_contact_email_warning")
    resolve_weekday_display = text("get_weekday_display_info")
    resolve_time_info = text("get_time_info")
    resolve_age_info = text("get_age_info")
    resolve_permissions = flags_of(guards.group_permissions, guards.GroupPermissions)


def waiters():
    """Waiters with their invitations and the invited groups loaded in bulk.

    Both waiter schemas name the latest invitation's group, and the detail
    lists every invitation with its group.
    """
    return MemberWaitingList.objects.prefetch_related(
        Prefetch(
            "invitationtogroup_set", queryset=InvitationToGroup.objects.select_related("group")
        )
    )


def excursion_detail():
    """Excursions with the relations :class:`ExcursionOut` resolves loaded in bulk.

    The counts read the youth leaders and the member list from these
    prefetches; the youth leaders are named by :class:`MemberRef` only. The
    leaders of its groups are what ``is_leader`` asks about.
    """
    return Freizeit.objects.prefetch_related(
        "groups__leiters",
        "activity",
        "jugendleiter",
        Prefetch("membersonlist", queryset=NewMemberOnList.objects.select_related("member")),
    )


def prefetch_excursion_leaders(lookup="jugendleiter"):
    """Prefetch an excursion's youth leaders for :class:`ExcursionBrief`.

    The brief reads only their ids, so the full member rows are not loaded.
    ``lookup`` reaches the leaders from another model.
    """
    return Prefetch(lookup, queryset=Member.objects.only("pk"))


class ExcursionBrief(ModelSchema):
    id: int
    code: str
    date: datetime
    # Back the list's group + participant filters (the admin's list_filter).
    groups: list[GroupBrief] = []
    participant_ids: list[int] = []
    # Participants without the youth leaders, as ``ExcursionOut`` counts them;
    # the start page shows it next to each of the user's excursions.
    participant_count: int = 0
    # Gated as in ``ExcursionOut``: null without members.view_approval_excursion.
    approved: bool | None = None

    class Meta:
        model = Freizeit
        # ``place`` and ``approved`` back the admin list columns.
        fields = ["name", "place"]

    resolve_approved = gated(field_permission(EXCURSION, "approved"), "approved")

    @staticmethod
    def resolve_participant_count(obj) -> int:
        # From the prefetched rows, like ``participant_ids``: no query per row.
        leaders = {j.pk for j in obj.jugendleiter.all()}
        return len({mol.member_id for mol in obj.membersonlist.all()} - leaders)

    @staticmethod
    def resolve_participant_ids(obj) -> list[int]:
        # Anyone on the member list OR a youth leader — matches the admin's
        # ParticipantFilter (Q(membersonlist__member) | Q(jugendleiter)).
        member_ids = {mol.member_id for mol in obj.membersonlist.all()}
        member_ids |= {j.pk for j in obj.jugendleiter.all()}
        return sorted(member_ids)


class ActivityCategoryBrief(Schema):
    """Identity representation of an activity category (M2M selector option)."""

    id: int
    name: str


class ExcursionOut(ModelSchema):
    id: int
    date: datetime
    end: datetime
    code: str
    tour_type_str: str
    tour_approach_str: str
    difficulty_str: str
    night_count: int
    duration: float
    staff_count: int
    participant_count: int
    head_count: int
    # The id of the associated statement (Statement.excursion is a OneToOne), or
    # null when the excursion has no statement yet. Lets the SPA statement tab
    # detect / reach the excursion's abrechnung.
    statement_id: int | None = None
    groups: list[GroupBrief]
    # Names only, as in the admin's select: seeing an excursion does not imply
    # seeing its youth leaders' records.
    jugendleiter: list[MemberRef]
    activity: list[ActivityCategoryBrief]
    # The admin's ``field_view_permissions`` (FreizeitAdmin): null without
    # members.view_approval_excursion. ``approved_extra_youth_leader_count``
    # shares the fieldset but was never hidden.
    approved: bool | None = None
    approval_comments: str | None = None
    permissions: guards.ExcursionPermissions

    class Meta:
        model = Freizeit
        fields = [
            "name",
            "place",
            "postcode",
            "destination",
            "description",
            "tour_type",
            "tour_approach",
            "kilometers_traveled",
            "no_costs",
            "difficulty",
            "approved_extra_youth_leader_count",
        ]

    resolve_approved = gated(field_permission(EXCURSION, "approved"), "approved")
    resolve_approval_comments = gated(
        field_permission(EXCURSION, "approval_comments"), "approval_comments"
    )

    @staticmethod
    def resolve_statement_id(obj) -> int | None:
        # Statement.excursion is a OneToOne; the reverse accessor raises
        # DoesNotExist (not AttributeError) when absent, so guard with hasattr.
        return obj.statement.pk if hasattr(obj, "statement") else None

    resolve_tour_type_str = attr("get_tour_type")
    resolve_tour_approach_str = attr("get_tour_approach")
    resolve_difficulty_str = display("difficulty")
    resolve_permissions = flags_of(guards.excursion_permissions, guards.ExcursionPermissions)


class ExcursionUpdate(Schema):
    """Editable excursion fields (every editable change-view field).

    All fields optional for PATCH semantics; only supplied fields are applied.
    ``approved`` and ``approval_comments`` are gated on
    ``members.manage_approval_excursion`` in the route, as in the admin's
    ``field_change_permissions``; ``approved_extra_youth_leader_count`` shares
    their fieldset but, as in the admin, only needs the change permission on
    the excursion. Relations
    (``groups``, ``jugendleiter``, ``activity``) are applied via ids.
    """

    name: str | None = None
    place: str | None = None
    postcode: str | None = None
    destination: str | None = None
    date: datetime | None = None
    end: datetime | None = None
    description: str | None = None
    difficulty: int | None = None
    tour_type: int | None = None
    tour_approach: int | None = None
    kilometers_traveled: int | None = None
    no_costs: bool | None = None
    group_ids: list[int] | None = None
    jugendleiter_ids: list[int] | None = None
    activity_ids: list[int] | None = None
    approved_extra_youth_leader_count: int | None = None
    # Gated on members.manage_approval_excursion.
    approved: bool | None = None
    approval_comments: str | None = None


# The approval fields of FreizeitAdmin: read-only without
# members.manage_approval_excursion (field_change_permissions) and hidden, so
# also read-only, without members.view_approval_excursion
# (field_view_permissions).
EXCURSION_APPROVAL_FIELDS = ("approved", "approval_comments")


class ExcursionCreate(Schema):
    """Create payload for an excursion.

    ``difficulty`` and ``tour_type`` are required (no model default); other
    scalars fall back to the model defaults when omitted. Relations
    (``group_ids`` / ``jugendleiter_ids`` / ``activity_ids``) are applied in the
    route. Approval fields are not settable at create (they mirror the admin's
    permission-gated Approval fieldset, edited afterwards). ``participant_ids``
    are the members put on the excursion right away, like the participants the
    admin's add form was pre-filled with (``?members=``) from a member selection.
    """

    name: str | None = None
    place: str | None = None
    postcode: str | None = None
    destination: str | None = None
    date: datetime | None = None
    end: datetime | None = None
    description: str | None = None
    difficulty: int
    tour_type: int
    tour_approach: int | None = None
    kilometers_traveled: int | None = None
    no_costs: bool | None = None
    group_ids: list[int] = []
    jugendleiter_ids: list[int] = []
    activity_ids: list[int] = []
    participant_ids: list[int] = []


class MemberUpdate(Schema):
    """Editable member fields (every non-readonly change-view field).

    All fields optional for PATCH semantics; only supplied fields are applied.
    Per-field permission gates (``group`` → ``may_change_member_group``; ``user``
    → ``may_set_auth_user``; the organizational fields → ``may_change_organizationals``)
    are enforced in the route, not here.
    """

    prename: str | None = None
    lastname: str | None = None
    email: str | None = None
    alternative_email: str | None = None
    phone_number: str | None = None
    birth_date: Date | None = None
    gender: int | None = None
    street: str | None = None
    plz: str | None = None
    town: str | None = None
    address_extra: str | None = None
    country: str | None = None
    iban: str | None = None
    join_date: Date | None = None
    leave_date: Date | None = None
    dav_badge_no: str | None = None
    ticket_no: str | None = None
    swimming_badge: bool | None = None
    climbing_badge: str | None = None
    alpine_experience: str | None = None
    allergies: str | None = None
    medication: str | None = None
    tetanus_vaccination: str | None = None
    legal_guardians: str | None = None
    comments: str | None = None
    active: bool | None = None
    photos_may_be_taken: bool | None = None
    may_cancel_appointment_independently: bool | None = None
    # Relational fields (applied via *_id / .set() in the route).
    group_ids: list[int] | None = None
    user_id: int | None = None
    # Per-field permission-gated (members.may_change_organizationals).
    good_conduct_certificate_presented_date: Date | None = None
    dav_other_section: bool | None = None
    has_key: bool | None = None
    has_free_ticket_gym: bool | None = None


# Fields gated on members.may_change_organizationals (Organizational fieldset).
MEMBER_ORGANIZATIONAL_FIELDS = (
    "good_conduct_certificate_presented_date",
    "has_key",
    "has_free_ticket_gym",
    "dav_other_section",
)


class RegistrationBrief(ModelSchema):
    """List representation of an unconfirmed registration (MemberUnconfirmedProxy).

    Backs the admin's registration ``list_display`` columns: name, birth date,
    age, groups, email-confirmation flags and whether the signed registration
    form was uploaded.
    """

    id: int
    name: str
    age: int | None = None
    groups: list[str] = []
    registration_form_uploaded: bool = False

    class Meta:
        model = Member
        fields = [
            "prename",
            "lastname",
            "email",
            "alternative_email",
            "birth_date",
            "confirmed_mail",
            "confirmed_alternative_mail",
        ]

    resolve_age = staticmethod(age_of)
    resolve_groups = names("group")

    @staticmethod
    def resolve_registration_form_uploaded(obj) -> bool:
        return bool(obj.registration_form)


class TrainingBrief(ModelSchema):
    id: int
    member_id: int
    member_name: str
    category_id: int
    category_name: str
    activities: list[str] = []
    certificate: str | None = None
    permissions: guards.TrainingPermissions

    class Meta:
        model = MemberTraining
        fields = ["title", "date", "participated", "passed"]

    resolve_member_name = attr("member.name")
    resolve_category_name = attr("category.name")
    resolve_activities = names("activity")

    @staticmethod
    def resolve_certificate(obj) -> str | None:
        # ``GET /trainings`` lists trainings whose certificate the caller may not open.
        if getattr(obj, "hide_certificate", False):
            return None
        return obj.certificate.url if obj.certificate else None

    resolve_permissions = flags_of(guards.training_permissions, guards.TrainingPermissions)


class TrainingOut(ModelSchema):
    id: int
    member: MemberRef
    category: str
    category_id: int
    activities: list[str]
    activity_ids: list[int] = []
    certificate: str | None = None
    permissions: guards.TrainingPermissions

    class Meta:
        model = MemberTraining
        fields = ["title", "date", "comments", "participated", "passed"]

    resolve_category = attr("category.name")
    resolve_activities = names("activity")
    resolve_activity_ids = ids("activity")
    resolve_permissions = flags_of(guards.training_permissions, guards.TrainingPermissions)


class MemberTrainingUpdate(Schema):
    """Editable training fields (the change-view fields, JSON-editable).

    All fields optional for PATCH semantics; only supplied fields are applied.
    ``member``/``category`` are set via their ids, ``activity`` via a list of
    ids. The ``certificate`` file is uploaded via a separate multipart route and
    is intentionally not part of this JSON schema.
    """

    title: str | None = None
    comments: str | None = None
    participated: bool | None = None
    passed: bool | None = None
    date: Date | None = None
    member_id: int | None = None
    category_id: int | None = None
    activity_ids: list[int] | None = None


class MemberTrainingCreate(Schema):
    """Create payload for a training record.

    ``member_id``, ``title`` and ``category_id`` are required (the model's
    non-null fields); ``activity_ids`` (M2M) is applied in the route.
    """

    title: str
    member_id: int
    category_id: int
    date: Date | None = None
    comments: str | None = None
    participated: bool | None = None
    passed: bool | None = None
    activity_ids: list[int] = []


class GroupUpdate(Schema):
    """Editable group fields (every editable change-view field).

    All fields optional for PATCH semantics; only supplied fields are applied.
    ``leiters`` (M2M) and ``contact_email`` (FK) are applied via ids in the route.
    """

    name: str | None = None
    description: str | None = None
    show_website: bool | None = None
    year_from: int | None = None
    year_to: int | None = None
    weekday: int | None = None
    start_time: time | None = None
    end_time: time | None = None
    show_website_year: bool | None = None
    show_website_weekday: bool | None = None
    show_website_time: bool | None = None
    show_website_contact_email: bool | None = None
    show_website_registration: bool | None = None
    contact_email_id: int | None = None
    leiter_ids: list[int] | None = None


class GroupCreate(Schema):
    """Create payload for a group (``name`` required, everything else optional).

    Omitted scalar fields fall back to the model defaults; ``leiter_ids`` (M2M)
    and ``contact_email_id`` (FK) are applied in the route.
    """

    name: str
    description: str | None = None
    show_website: bool | None = None
    year_from: int | None = None
    year_to: int | None = None
    weekday: int | None = None
    start_time: time | None = None
    end_time: time | None = None
    contact_email_id: int | None = None
    leiter_ids: list[int] = []


def prefetch_klettertreff_leaders():
    """Prefetch a Klettertreff's youth leaders, loading only their names.

    Every Klettertreff schema names its youth leaders by :class:`MemberRef` or
    by name alone, so nothing else is read.
    """
    return Prefetch("jugendleiter", queryset=Member.objects.only("pk", "prename", "lastname"))


def klettertreff_attendees():
    """Klettertreff attendees with the name of the member for :class:`MemberRef`.

    Ordered by id (the model has no default ordering), so the detail and the
    attendees endpoint list them in the same, stable order.
    """
    return (
        KlettertreffAttendee.objects.select_related("member")
        .only("klettertreff", "member__prename", "member__lastname")
        .order_by("id")
    )


class KlettertreffAttendeeOut(Schema):
    """A klettertreff's attendee (admin ``KlettertreffAttendeeInline``).

    ``id`` is the attendee row's own id, which removing the attendee needs; the
    member is named by :class:`MemberRef` only, since attendance pages show no
    more than the name.
    """

    id: int
    klettertreff_id: int
    member: MemberRef


class KlettertreffBrief(ModelSchema):
    id: int
    group: GroupBrief
    jugendleiter: list[str] = []
    permissions: guards.KlettertreffPermissions

    class Meta:
        model = Klettertreff
        fields = ["date", "location", "topic"]

    resolve_jugendleiter = names("jugendleiter")
    resolve_permissions = flags_of(guards.klettertreff_permissions, guards.KlettertreffPermissions)


class KlettertreffOverviewRow(Schema):
    """A person in the Klettertreff overview and the selected dates they were at."""

    member: MemberRef
    klettertreff_ids: list[int]


class KlettertreffOverviewOut(Schema):
    """``KlettertreffAdmin.overview``: who led and who attended which date.

    ``klettertreffs`` are the columns, oldest first. ``youth_leaders`` lists
    every youth leader with the dates they led, ``members`` the members of the
    chosen group (or every member) with the dates they attended.
    """

    klettertreffs: list[KlettertreffBrief]
    youth_leaders: list[KlettertreffOverviewRow]
    members: list[KlettertreffOverviewRow]


class KlettertreffOut(ModelSchema):
    id: int
    group: GroupBrief
    jugendleiter: list[MemberRef]
    attendees: list[KlettertreffAttendeeOut]
    permissions: guards.KlettertreffPermissions

    class Meta:
        model = Klettertreff
        fields = ["date", "location", "topic"]

    resolve_attendees = attr("klettertreffattendee_set")
    resolve_permissions = flags_of(guards.klettertreff_permissions, guards.KlettertreffPermissions)


class KlettertreffCreate(Schema):
    """Create payload for a Klettertreff (``group_id`` required)."""

    date: Date | None = None
    location: str | None = None
    topic: str | None = None
    group_id: int
    jugendleiter_ids: list[int] = []


KlettertreffUpdate = patch_of(
    KlettertreffCreate,
    "KlettertreffUpdate",
    """Editable Klettertreff fields (every editable change-view field).

    All fields optional for PATCH semantics; only supplied fields are applied.
    ``group`` (FK) and ``jugendleiter`` (M2M) are applied via ids in the route.
    """,
)


class MemberNoteListBrief(ModelSchema):
    id: int
    permissions: guards.NoteListRowPermissions

    class Meta:
        model = MemberNoteList
        fields = ["title", "date"]

    resolve_permissions = flags_of(guards.note_list_row_permissions, guards.NoteListRowPermissions)


class MemberNoteListOut(ModelSchema):
    """A note list with the members on it, named by :class:`MemberRef` only.

    The global ``view_membernotelist`` does not imply seeing the members'
    records; the admin's inline rendered just their names.
    """

    id: int
    members: list[MemberRef]
    permissions: guards.NoteListPermissions

    class Meta:
        model = MemberNoteList
        fields = ["title", "date"]

    @staticmethod
    def resolve_members(obj):
        return [mol.member for mol in obj.membersonlist.all()]

    resolve_permissions = flags_of(guards.note_list_permissions, guards.NoteListPermissions)


class MemberNoteListUpdate(Schema):
    """Editable member-note-list fields (the change-view fields).

    All fields optional for PATCH semantics; only supplied fields are applied.
    """

    title: str | None = None
    date: Date | None = None


class MemberNoteListCreate(Schema):
    """Create payload for a member note list (both fields optional)."""

    title: str | None = None
    date: Date | None = None


class MemberCreate(Schema):
    """Create payload for a member.

    Mirrors the required subset of the admin add form: ``prename`` / ``lastname``
    / ``gender`` are the model's non-defaulted fields; ``email`` and group
    membership are collected too (the admin form requires them). Other fields
    default per the model and are edited afterwards. ``group_ids`` (M2M) is
    applied in the route.
    """

    prename: str
    lastname: str
    gender: int
    email: str | None = None
    birth_date: Date | None = None
    phone_number: str | None = None
    comments: str | None = None
    group_ids: list[int] = []


class WaiterInviteIn(Schema):
    """Group selection + optional custom invitation text for the invite action."""

    group_id: int
    # When omitted, the group's default invitation template is used (mirrors the
    # admin's two-step form, which prefills the same template for editing).
    text: str | None = None
    # A group without a contact email is refused (422 on this field) unless the
    # caller acknowledges inviting without one; the mail then goes without CC.
    confirm_without_contact_email: bool = False


class WaiterPromoteIn(Schema):
    """The group of the unconfirmed registration a waiter is promoted to."""

    group_id: int


class ForceConfirmIn(Schema):
    """Explicit acknowledgement for overriding the alternative email confirmation."""

    # Must be ``true``: the override is deliberate, like the admin's required
    # checkbox it replaces. Strict, so only a JSON ``true`` counts (not ``"yes"``
    # or ``1``); a missing or ``false`` value is refused with a field error.
    acknowledge: StrictBool = False


# ``InvitationToGroup.status_code()``; ``status`` carries the translated label.
InvitationStatus = Literal["undecided", "confirmed", "rejected", "expired"]


class InvitationBrief(ModelSchema):
    """Read-only representation of a waiter's group invitation (admin inline)."""

    id: int
    group: GroupBrief
    status: str
    status_code: InvitationStatus
    permissions: guards.InvitationPermissions

    class Meta:
        model = InvitationToGroup
        fields = ["date", "confirmed_at", "note"]

    resolve_status = text("status")
    resolve_permissions = flags_of(guards.invitation_permissions, guards.InvitationPermissions)


class InvitationUpdate(Schema):
    """The editable field of a waiter's group invitation."""

    note: str | None = None


def latest_invitation_status(waiter) -> str | None:
    invitation = waiter.latest_invitation()
    return invitation.status_code() if invitation else None


def latest_invitation_note(waiter) -> str:
    invitation = waiter.latest_invitation()
    return invitation.note if invitation else ""


class WaiterBrief(ModelSchema):
    id: int
    name: str
    age: int | None = None
    latest_group_invitation: str
    latest_group_invitation_status: InvitationStatus | None = None
    latest_group_invitation_note: str = ""
    waiting_confirmed: bool | None = None
    permissions: guards.WaiterPermissions

    class Meta:
        model = MemberWaitingList
        # The remaining fields back the admin ``list_display`` columns so the
        # SPA can search / filter / sort client-side.
        fields = [
            "prename",
            "lastname",
            "email",
            "birth_date",
            "gender",
            "application_date",
            "confirmed_mail",
            "sent_reminders",
        ]

    resolve_age = staticmethod(age_of)
    resolve_latest_group_invitation_status = staticmethod(latest_invitation_status)
    resolve_latest_group_invitation_note = staticmethod(latest_invitation_note)
    resolve_permissions = flags_of(guards.waiter_permissions, guards.WaiterPermissions)


class WaiterOut(ModelSchema):
    id: int
    name: str
    age: int | None = None
    gender_str: str
    waiting_confirmed: bool | None = None
    latest_group_invitation: str
    latest_group_invitation_status: InvitationStatus | None = None
    invitations: list[InvitationBrief] = []
    permissions: guards.WaiterPermissions

    class Meta:
        model = MemberWaitingList
        fields = [
            "prename",
            "lastname",
            "email",
            "birth_date",
            "gender",
            "application_text",
            "application_date",
            "comments",
            "confirmed_mail",
            "sent_reminders",
        ]

    resolve_age = staticmethod(age_of)
    resolve_latest_group_invitation_status = staticmethod(latest_invitation_status)

    @staticmethod
    def resolve_invitations(obj):
        return sorted(obj.invitationtogroup_set.all(), key=lambda inv: inv.pk, reverse=True)

    resolve_permissions = flags_of(guards.waiter_permissions, guards.WaiterPermissions)


class WaiterUpdate(Schema):
    """Editable waiting-list fields (the change-view fields).

    All fields optional for PATCH semantics; only supplied fields are applied.
    """

    prename: str | None = None
    lastname: str | None = None
    email: str | None = None
    birth_date: Date | None = None
    gender: int | None = None
    application_text: str | None = None
    comments: str | None = None


# --- object permission rows (PermissionMember, PermissionGroup) -----------


class AclGrantsOut(Schema):
    """Resolves the ids of an ACL row's grantees; subclasses declare the fields."""

    resolve_list_member_ids = ids("list_members")
    resolve_view_member_ids = ids("view_members")
    resolve_change_member_ids = ids("change_members")
    resolve_delete_member_ids = ids("delete_members")
    resolve_list_group_ids = ids("list_groups")
    resolve_view_group_ids = ids("view_groups")
    resolve_change_group_ids = ids("change_groups")
    resolve_delete_group_ids = ids("delete_groups")


class AclGrantsIn(Schema):
    """The grantee sets of an ACL row; each one supplied replaces the stored set."""

    list_member_ids: list[int] | None = None
    view_member_ids: list[int] | None = None
    change_member_ids: list[int] | None = None
    delete_member_ids: list[int] | None = None
    list_group_ids: list[int] | None = None
    view_group_ids: list[int] | None = None
    change_group_ids: list[int] | None = None
    delete_group_ids: list[int] | None = None


# --- selector / choice schemas -------------------------------------------


class ActivityCategoryOut(ModelSchema):
    id: int
    ljp_category_display: str

    class Meta:
        model = ActivityCategory
        fields = ["name", "ljp_category", "description"]

    resolve_ljp_category_display = display("ljp_category")


class ActivityCategoryUpdate(Schema):
    """Create/patch payload for an activity category (all fields required for
    create; all optional for PATCH — only supplied fields are applied)."""

    name: str | None = None
    ljp_category: str | None = None
    description: str | None = None


class TrainingCategoryOut(ModelSchema):
    id: int

    class Meta:
        model = TrainingCategory
        fields = ["name", "permission_needed"]


class TrainingCategoryUpdate(Schema):
    """Create/patch payload for a training category."""

    name: str | None = None
    permission_needed: bool | None = None


class EnumChoice(Schema):
    """A single option of a members-app choice field (Member/Group/Freizeit/
    ActivityCategory/LJPProposal).

    Consumed by ``GET /enums``, ``GET /activities/enums`` and ``GET
    /public/enums`` so the SPA can render labelled ``<select>`` controls
    instead of mirroring ``members.models`` choice lists in TypeScript.
    ``default`` marks the field's model default, which is what a blank create
    form preselects; a field without one marks nothing and the form falls
    back to the first option.
    """

    value: Any
    label: str
    default: bool


# Rebuild MemberOut now that ExcursionBrief (used as a forward reference in
# ``activities``) is defined.
MemberOut.model_rebuild()
