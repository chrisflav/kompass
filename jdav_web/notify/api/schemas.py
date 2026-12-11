from typing import Literal

from contrib.api.flags import flags
from mailer.recipients import RecipientSet
from members.api.schemas import GroupBrief
from members.api.schemas import MemberRef
from ninja import ModelSchema
from ninja import Schema

from ..models import NotificationRule
from .guards import is_duty
from .guards import rule_permissions
from .guards import RulePermissions

Mode = Literal["immediate", "daily"]


class DynamicSetOut(Schema):
    name: str
    label: str


class TriggerOut(Schema):
    """A trigger a rule can be about. ``duty``: Kompass's own, with a seeded
    rule that cannot be changed; no new rule can be made for it."""

    name: str
    label: str
    duty: bool
    dynamic: list[DynamicSetOut]


class RuleOut(ModelSchema):
    """A rule. ``without_account``: how many of the single members and the
    groups' members have no account, so a configurable trigger never mails
    them (D-N2); always 0 for a duty rule."""

    id: int
    label: str
    duty: bool
    dynamic: list[str]
    mode: Mode
    to_groups: list[GroupBrief]
    to_members: list[MemberRef]
    created_by: MemberRef | None = None
    without_account: int
    permissions: RulePermissions

    class Meta:
        model = NotificationRule
        fields = ["trigger", "opt_out_allowed", "active"]

    @staticmethod
    def resolve_duty(obj) -> bool:
        return is_duty(obj)

    @staticmethod
    def resolve_label(obj) -> str:
        return str(obj.label)

    @staticmethod
    def resolve_without_account(obj) -> int:
        if is_duty(obj):
            return 0
        static = RecipientSet(groups=list(obj.to_groups.all()), members=list(obj.to_members.all()))
        return static.members_for().filter(user__isnull=True).count()

    @staticmethod
    def resolve_permissions(obj, context):
        return flags(context, rule_permissions, obj, RulePermissions)


class RuleIn(Schema):
    trigger: str
    dynamic: list[str] = []
    to_groups: list[int] = []
    to_members: list[int] = []
    mode: Mode = "immediate"
    opt_out_allowed: bool = True
    active: bool = True


class MyRuleOut(Schema):
    """A rule that reaches the caller. A duty rule (``opt_out_allowed`` false)
    cannot be opted out of."""

    id: int
    label: str
    duty: bool
    opt_out_allowed: bool
    opted_out: bool


class MyOptOutIn(Schema):
    opted_out: bool


class OptOutInfo(Schema):
    """The rule behind an opt-out link, and whether its member has opted out."""

    rule: str
    name: str
    opt_out_allowed: bool
    opted_out: bool


class OptOutIn(Schema):
    key: str
    #: false to get the notification again
    opted_out: bool = True
