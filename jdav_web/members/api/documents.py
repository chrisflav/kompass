"""Document / artifact generation endpoints for the members API.

Per ``MIGRATION.md`` the backend generates PDFs / spreadsheets / documents on
request and serves them as artifacts. These routes own the generator functions
(``members.pdf`` / ``members.excel``, including the shared
``generate_crisis_intervention_list_pdf`` helper), each behind the permission
gate the retired admin enforced:

* **group overview / checklist** — the plain ``members.view_group`` permission.
* **excursion / note-list documents** — the ``may_view_excursion`` /
  ``may_view_notelist`` gate, i.e. ``view_global_member`` *or* a linked member
  that ``may_view`` every member on the list. That is the
  ``members.view_obj_member`` object permission (``may_view |
  view_global_member``) of each member on the list, decided for the whole list
  in one query (see :func:`_authorize_view_members`).

The generators return ready-made :class:`~django.http.HttpResponse` objects
(``serve_and_discard``) that already carry the correct ``Content-Type``
and ``Content-Disposition``; django-ninja returns such a response verbatim, so
the routes declare no ``response`` schema.
"""

from datetime import date

from contrib.api.perms import authorize
from contrib.api.perms import get_authorized
from contrib.media import ensure_media_dir
from contrib.media import serve_and_discard
from contrib.tex import TexSafe
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.db.models import Prefetch
from django.db.models import prefetch_related_objects
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from finance.models import Bill
from members.excel import generate_group_overview
from members.excel import generate_ljp_vbk
from members.models import Freizeit
from members.models import Group
from members.models import Member
from members.models import MemberNoteList
from members.models import NewMemberOnList
from members.models import WEEKDAYS
from members.pdf import fill_pdf_form
from members.pdf import generate_crisis_intervention_list_pdf
from members.pdf import NO_PUBLIC_GROUPS
from members.pdf import render_docx
from members.pdf import render_tex
from members.pdf import render_tex_with_attachments
from ninja import Router
from ninja import Schema
from utils import mondays_until_nth

router = Router()


# --- request schemas ------------------------------------------------------


class AdHocCrisisListIn(Schema):
    """Fields the admin's ``CrisisInterventionListForm`` collects for an ad-hoc
    crisis intervention list, plus the explicit member selection.
    """

    activity: str
    place: str
    start_date: date
    end_date: date
    description: str = ""
    member_ids: list[int]
    youth_leader_ids: list[int] = []
    group_ids: list[int] = []


class SjrInvoiceOut(Schema):
    """A bill the SJR application can embed as its invoice.

    ``label`` is the choice text of the admin's ``GenerateSjrForm``:
    ``"<short description>: <explanation> (<amount>€)"``.
    """

    id: int
    label: str


class SjrApplicationIn(Schema):
    """The invoice selection the admin's ``GenerateSjrForm`` collects.

    ``bill_id`` identifies the bill whose uploaded proof is embedded as the
    invoice attachment; ``None`` produces the application without an invoice.
    """

    bill_id: int | None = None


# --- helpers --------------------------------------------------------------


def _authorize_view_members(request, member_ids):
    """Raise :class:`PermissionDenied` unless the user may view every member in ``member_ids``.

    ``view_global_member or all(may_view(...))``, which is
    ``members.view_obj_member`` (``view_global_member | may_view``) for each
    of them, decided in one query rather than in some twenty per member:
    :meth:`~members.models.Member.member_acl_q` with ``unconfirmed`` accepts
    exactly the members :meth:`~members.models.Member.may_view` does, the
    unconfirmed ones on a list included.
    """
    member_ids = set(member_ids)
    if not member_ids or request.user.has_perm("members.view_global_member"):
        return
    member = getattr(request.user, "member", None)
    viewable = set()
    if member is not None:
        viewable = set(
            Member._base_manager.filter(pk__in=member_ids)
            .filter(member.member_acl_q("view", unconfirmed=True))
            .values_list("pk", flat=True)
        )
    if member_ids - viewable:
        raise PermissionDenied("members.view_obj_member")


def authorize_list_members(request, memberlist):
    """Reproduce the admin's ``may_view_excursion`` / ``may_view_notelist`` gate.

    Loads the list with its members once, onto ``memberlist``: every
    ``memberlist.membersonlist.all()`` after this (the documents' templates,
    :meth:`~members.models.Freizeit.members_on_list`) reads those rows rather
    than one query for the list and one more per member.

    The list itself first: an excursion or note list one may not see gives no
    documents, even if one may see each of its members (or it has none).
    """
    if isinstance(memberlist, Freizeit):
        authorize(request, "members.view_obj_freizeit", memberlist)
    else:
        authorize(request, "members.view_membernotelist")
    prefetch_related_objects(
        [memberlist],
        Prefetch("membersonlist", queryset=NewMemberOnList.objects.select_related("member")),
    )
    _authorize_view_members(request, (mol.member_id for mol in memberlist.membersonlist.all()))


def require_ljp_proposal(excursion):
    """Mirror ``decorate_download``: the LJP downloads need an LJP proposal."""
    if not hasattr(excursion, "ljpproposal"):
        raise ValidationError(
            _("This excursion does not have a LJP proposal. Please add one and try again.")
        )


def guard_ljp_documents(request, excursion):
    """The gate of the seminar documents: the participants, and an LJP proposal."""
    authorize_list_members(request, excursion)
    require_ljp_proposal(excursion)


def guard_ljp_proofs(request, excursion):
    """The gate of the LJP proofs, which also need the excursion's statement."""
    guard_ljp_documents(request, excursion)
    if not hasattr(excursion, "statement"):
        raise ValidationError(_("This excursion does not have a statement."))


# --- group documents ------------------------------------------------------


@router.post("/groups/overview")
def group_overview(request):
    """Excel overview of all groups (``GroupAdmin.group_overview``).

    Gated on ``members.view_group``.
    """
    authorize(request, "members.view_group")
    filename = generate_group_overview(all_groups=Group.objects.all())
    return serve_and_discard(filename, "application/xlsx")


@router.post("/groups/checklist")
def group_checklist(request):
    """PDF attendance checklist for the public groups (``group_checklist``).

    Gated on ``members.view_group``.
    """
    authorize(request, "members.view_group")
    groups = Group.objects.filter(show_website=True)
    if not groups.exists():
        # Every page of the checklist is one public group, so without them
        # pdflatex has nothing to typeset and quietly writes a zero-byte PDF
        # (see ``TexRenderError``). Say why instead of handing that out.
        raise ValidationError(NO_PUBLIC_GROUPS)
    ensure_media_dir()
    n_weeks = settings.GROUP_CHECKLIST_N_WEEKS
    n_members = settings.GROUP_CHECKLIST_N_MEMBERS
    context = {
        "groups": groups,
        "settings": settings,
        "week_range": range(n_weeks),
        "member_range": range(n_members),
        "dates": mondays_until_nth(n_weeks),
        "weekdays": [long for i, long in WEEKDAYS],
        # LaTeX on purpose, from the configuration rather than a user
        "header_text": TexSafe(settings.GROUP_CHECKLIST_TEXT),
    }
    return render_tex("Gruppen-Checkliste", "members/group_checklist.tex", context)


# --- excursion documents --------------------------------------------------


@router.post("/excursions/{excursion_id}/crisis-intervention-list")
def excursion_crisis_intervention_list(request, excursion_id: int):
    """Crisis intervention list PDF for an excursion (``crisis_intervention_list``)."""
    excursion = get_authorized(request, Freizeit, excursion_id, authorize_list_members)
    members = [mol.member for mol in excursion.membersonlist.all()]
    return generate_crisis_intervention_list_pdf(
        name=excursion.name,
        description=excursion.description,
        code=excursion.code,
        place=excursion.place,
        destination=excursion.destination,
        groups=excursion.groups.all(),
        staff=excursion.jugendleiter.all(),
        start_date=excursion.date,
        end_date=excursion.end,
        tour_type=excursion.get_tour_type_display(),
        tour_approach=excursion.get_tour_approach_display(),
        members=members,
    )


@router.post("/excursions/{excursion_id}/notes-list")
def excursion_notes_list(request, excursion_id: int):
    """Notes / skills overview PDF for an excursion (``notes_list``)."""
    excursion = get_authorized(request, Freizeit, excursion_id, authorize_list_members)
    people, skills = excursion.skill_summary
    context = dict(memberlist=excursion, people=people, skills=skills, settings=settings)
    return render_tex(
        f"{excursion.code}_{excursion.name}_Notizen",
        "members/notes_list.tex",
        context,
        date=excursion.date,
    )


@router.post("/excursions/{excursion_id}/seminar-vbk")
def excursion_seminar_vbk(request, excursion_id: int):
    """Filled LJP V-BK Excel form for a seminar (``download_seminar_vbk``)."""
    excursion = get_authorized(request, Freizeit, excursion_id, guard_ljp_documents)
    filename = generate_ljp_vbk(excursion)
    return serve_and_discard(filename, "application/xlsx")


@router.post("/excursions/{excursion_id}/seminar-report-docx")
def excursion_seminar_report_docx(request, excursion_id: int):
    """Seminar report as a Word document (``download_seminar_report_docx``)."""
    excursion = get_authorized(request, Freizeit, excursion_id, guard_ljp_documents)
    title = excursion.ljpproposal.title
    context = dict(memberlist=excursion, settings=settings)
    return render_docx(
        f"{excursion.code}_{title}_Seminarbericht",
        "members/seminar_report_docx.tex",
        context,
        date=excursion.date,
    )


@router.post("/excursions/{excursion_id}/seminar-report-costs")
def excursion_seminar_report_costs(request, excursion_id: int):
    """Seminar cost / participant report PDF (``download_seminar_report_costs_and_participants``)."""
    excursion = get_authorized(request, Freizeit, excursion_id, guard_ljp_documents)
    title = excursion.ljpproposal.title
    context = dict(memberlist=excursion, settings=settings)
    return render_tex(
        f"{excursion.code}_{title}_TN_Kosten",
        "members/seminar_report.tex",
        context,
        date=excursion.date,
    )


@router.post("/excursions/{excursion_id}/ljp-proofs")
def excursion_ljp_proofs(request, excursion_id: int):
    """LJP proof PDF with the bill scans attached (``download_ljp_proofs``)."""
    excursion = get_authorized(request, Freizeit, excursion_id, guard_ljp_proofs)
    # Five figures below read the rules' result; resolve the draft once.
    statement = excursion.statement.pin_rule_result()
    all_bills = list(statement.bill_set.all())
    context = dict(
        statement=statement,
        excursion=excursion,
        all_bills=all_bills,
        total_bills=statement.total_bills_theoretic,
        total_allowance=statement.total_allowance,
        total_theoretic=statement.total_theoretic,
        allowance_to=statement.allowance_to,
        allowance_per_yl=statement.allowance_per_yl,
        settings=settings,
    )
    pdf_filename = f"{excursion.code}_{excursion.name}_LJP_Nachweis"
    attachments = [bill.proof.path for bill in all_bills if bill.proof]
    return render_tex_with_attachments(
        pdf_filename, "finance/ljp_statement.tex", context, attachments
    )


@router.get("/excursions/{excursion_id}/sjr-application/invoices", response=list[SjrInvoiceOut])
def excursion_sjr_invoices(request, excursion_id: int):
    """The invoices to choose from for the SJR application (``GenerateSjrForm``).

    The bills of the excursion's statement that carry an uploaded proof, gated
    like the application itself. Empty when the excursion has no statement.
    """
    excursion = get_authorized(request, Freizeit, excursion_id, authorize_list_members)
    statement = getattr(excursion, "statement", None)
    if statement is None:
        return []
    return [
        {
            "id": bill.pk,
            "label": f"{bill.short_description}: {bill.explanation} ({bill.amount:.2f}€)",
        }
        for bill in statement.bill_set.all()
        if bill.proof
    ]


@router.post("/excursions/{excursion_id}/sjr-application")
def excursion_sjr_application(request, excursion_id: int, payload: SjrApplicationIn):
    """Filled SJR application PDF for an excursion (``sjr_application``).

    ``payload.bill_id`` selects the bill whose proof is embedded as the invoice;
    the bill must belong to the excursion's statement and carry a proof.
    """
    excursion = get_authorized(request, Freizeit, excursion_id, authorize_list_members)
    selected_attachments = []
    if payload.bill_id is not None:
        bill = get_object_or_404(Bill, pk=payload.bill_id)
        statement = getattr(excursion, "statement", None)
        if statement is None or bill.statement_id != statement.pk:
            raise ValidationError(_("The selected invoice does not belong to this excursion."))
        if not bill.proof:
            raise ValidationError(_("The selected invoice has no uploaded proof."))
        selected_attachments = [bill.proof.path]
    context = excursion.sjr_application_fields()
    title = excursion.ljpproposal.title if hasattr(excursion, "ljpproposal") else excursion.name
    return fill_pdf_form(
        f"{excursion.code}_{title}_SJR_Antrag",
        "members/sjr_template.pdf",
        context,
        selected_attachments,
        date=excursion.date,
    )


# --- note-list documents --------------------------------------------------


@router.post("/note-lists/{notelist_id}/summary")
def note_list_summary(request, notelist_id: int):
    """PDF summary of a member note list (``MemberNoteListAdmin.summary``)."""
    notelist = get_authorized(request, MemberNoteList, notelist_id, authorize_list_members)
    context = dict(memberlist=notelist, settings=settings)
    return render_tex(
        f"{notelist.title}_Zusammenfassung",
        "members/notelist_summary.tex",
        context,
        date=notelist.date,
    )


# --- ad-hoc crisis intervention list --------------------------------------


@router.post("/crisis-intervention-list")
def ad_hoc_crisis_intervention_list(request, payload: AdHocCrisisListIn):
    """Crisis intervention list PDF for an ad-hoc activity.

    Mirrors ``MemberAdmin.create_crisis_intervention_list_view``: the members are
    selected explicitly (``member_ids``) and the remaining activity details come
    from the request body. The admin offered it, among the actions creating
    something from a selection, to whoever may create an excursion
    (``add_global_freizeit``, the guard of the ``create_excursion``
    capability), so that is required first. Every selected member is then
    authorized with ``view_obj_member`` because the list exposes their
    (emergency) data.
    """
    authorize(request, "members.add_global_freizeit")
    members = list(Member.objects.filter(pk__in=payload.member_ids))
    if not members:
        raise ValidationError(_("Invalid member selection."))
    _authorize_view_members(request, (member.pk for member in members))
    groups = Group.objects.filter(pk__in=payload.group_ids)
    youth_leaders = Member.objects.filter(pk__in=payload.youth_leader_ids)
    return generate_crisis_intervention_list_pdf(
        name=payload.activity,
        description=payload.description,
        code=f"K-{timezone.now():%y%m%d}",
        place=payload.place,
        destination="",
        groups=list(groups),
        staff=list(youth_leaders),
        start_date=payload.start_date,
        end_date=payload.end_date,
        tour_type="",
        tour_approach="",
        members=members,
    )
