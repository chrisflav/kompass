"""Rules of the members admin forms that the models don't carry."""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _
from members.models import Member


def youth_leaders():
    """The members the admin offered as leaders: those in ``YOUTH_LEADER_GROUP``.

    ``Member.objects`` holds confirmed members only, as in the admin forms.
    """
    return Member.objects.filter(group__name=settings.YOUTH_LEADER_GROUP).distinct()


def confirmed_members(ids, field):
    """The confirmed members ``ids`` names, refusing any other id.

    For the participants of an excursion: the admin's participant inline
    offered every confirmed member (``Member.objects``), not only those the
    editor may list.
    """
    requested = set(ids)
    members = Member.objects.filter(pk__in=requested)
    unknown = requested - set(members.values_list("pk", flat=True))
    if unknown:
        raise ValidationError(
            {
                field: [
                    _("Unknown members: %(ids)s")
                    % {"ids": ", ".join(str(pk) for pk in sorted(unknown))}
                ]
            }
        )
    return members


def check_iban(iban):
    """Refuse an IBAN that is set but invalid (``MemberAdminForm.clean_iban``)."""
    # See Member.iban_valid.
    from schwifty import IBAN

    if iban and not IBAN(iban, allow_invalid=True).is_valid:
        raise ValidationError({"iban": [_("The entered IBAN is not valid.")]})


def check_youth_leaders(ids, field, current=()):
    """Refuse leader ids that are not members of ``YOUTH_LEADER_GROUP``.

    The admin forms offered only those members as leaders of groups,
    excursions and Klettertreffs. Leaders the record already has stay
    accepted, so a leader who has since left that group doesn't block every
    later edit of the record.
    """
    new = set(ids) - set(current)
    if not new:
        return
    allowed = set(youth_leaders().filter(pk__in=new).values_list("pk", flat=True))
    if new - allowed:
        raise ValidationError(
            {
                field: [
                    _("Only members of the group %(group)s can be selected.")
                    % {"group": settings.YOUTH_LEADER_GROUP}
                ]
            }
        )
