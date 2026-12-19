from contrib.models import CommonModel
from contrib.rules import has_global_perm
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.utils.translation import gettext_lazy as _
from members.rules import is_leader


class NewMemberOnList(CommonModel):
    """
    Connects members to a list of members.
    """

    member = models.ForeignKey("Member", verbose_name=_("Member"), on_delete=models.CASCADE)
    content_type = models.ForeignKey(
        ContentType, on_delete=models.CASCADE, default=ContentType("members", "Freizeit").pk
    )
    object_id = models.PositiveIntegerField()
    memberlist = GenericForeignKey("content_type", "object_id")
    comments = models.TextField(_("Comment"), default="", blank=True)

    def __str__(self):
        return str(self.member)

    class Meta(CommonModel.Meta):
        verbose_name = _("Member")
        verbose_name_plural = _("Members")
        # Every read of a list (an excursion's participants, a note list) asks
        # for one ``(content_type, object_id)``; with only the content type
        # indexed that scanned every excursion's entries. The member list's
        # activity score asks, per member, for the excursions they took part
        # in: with ``member`` and ``content_type`` indexed only one by one,
        # SQLite picked the content type and scanned every excursion's entries
        # once per member.
        indexes = [
            models.Index(fields=["content_type", "object_id"], name="members_mol_list_idx"),
            models.Index(fields=["member", "content_type"], name="members_mol_member_idx"),
        ]
        rules_permissions = {
            "add_obj": is_leader,
            "view_obj": has_global_perm("members.view_global_freizeit") | is_leader,
            "change_obj": is_leader,
            "delete_obj": is_leader,
        }

    @property
    def comments_tex(self):
        raw = ". ".join(c for c in (self.member.comments, self.comments) if c).replace("..", ".")
        return raw if raw else "---"
