"""Fields only some may see, and the permission each needs.

The Django admin's ``field_view_permissions``, carried over to the API: an
object's schema leaves these fields empty for anyone without the permission
(``members.api.schemas``, ``finance.api.schemas``), and its history (the
audit trail's *Verlauf*) leaves out their names. One table, so the two agree.
"""

ORGANIZATIONAL = "members.may_change_organizationals"
APPROVAL = "members.view_approval_excursion"
PROCESSING = "finance.process_statementsubmitted"

#: ``{model label: {field name: permission}}``.
FIELD_VIEW_PERMISSIONS = {
    "members.member": {
        "user": "members.may_set_auth_user",
        "good_conduct_certificate_presented_date": ORGANIZATIONAL,
        "has_key": ORGANIZATIONAL,
        "has_free_ticket_gym": ORGANIZATIONAL,
    },
    "members.freizeit": {
        "approved": APPROVAL,
        "approval_comments": APPROVAL,
    },
    "finance.transaction": {
        "code": PROCESSING,
        "iban": PROCESSING,
    },
}


def field_permission(model, field):
    """The permission ``field`` of ``model`` needs to be seen, or ``None``."""
    return FIELD_VIEW_PERMISSIONS.get(model, {}).get(field)


def hidden_fields(user, model):
    """The fields of ``model`` that ``user`` may not see."""
    return {
        field
        for field, perm in FIELD_VIEW_PERMISSIONS.get(model, {}).items()
        if not user.has_perm(perm)
    }
