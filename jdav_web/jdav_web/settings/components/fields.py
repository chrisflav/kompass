# ruff: noqa F821
# Fields a deployment does not use and the Kompass hides (issue #179), per model:
#
#   [fields]
#   member_exclude = ["dav_badge_no", "ticket_no"]
#   excursion_exclude = ["postcode"]
#   group_exclude = ["contact_email"]
#
# The names are model field names; `members.checks` refuses unknown and
# required ones at startup. Hidden fields stay in the database and the API.
FIELDS_EXCLUDE = {
    model: get_var("fields", f"{model}_exclude", default=[])
    for model in ("member", "excursion", "group")
}
