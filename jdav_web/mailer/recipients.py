"""Who a mail goes to: a set of recipients, resolved to members.

``Message.submit`` builds one from its ``to_*`` fields. Templates (#44),
notifications (#28) and excursion invitations (#120) use the same set; see
``docs/source/development_manual/design-mail-notifications-registration.rst``,
section 1.1.
"""

from dataclasses import dataclass
from dataclasses import field

from django.db.models import Q
from members.models import Member


@dataclass
class RecipientSet:
    """The static part of a recipient set.

    The members of ``groups``, the single ``members``, the participants and
    leaders of ``excursion`` and the members on ``notelist``. Sets relative to
    an object (the leaders or the creator of it) come with the notifications.
    """

    groups: list = field(default_factory=list)
    members: list = field(default_factory=list)
    excursion: object = None
    notelist: object = None

    def members_for(self):
        """All members of the set, each once.

        Members of groups, single members and leaders count only if their
        registration is confirmed (``Member.objects``). Participants of the
        excursion and the note list count either way, as they did in
        ``Message.submit``.
        """
        query = Q(pk__in=Member.objects.filter(group__in=self.groups).values("pk"))
        query |= Q(pk__in=Member.objects.filter(pk__in=[m.pk for m in self.members]).values("pk"))
        if self.excursion is not None:
            query |= Q(pk__in=self.excursion.membersonlist.values("member"))
            query |= Q(pk__in=self.excursion.jugendleiter.values("pk"))
        if self.notelist is not None:
            query |= Q(pk__in=self.notelist.membersonlist.values("member"))
        return Member._base_manager.filter(query)
