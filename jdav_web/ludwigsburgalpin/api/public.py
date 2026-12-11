"""Public (unauthenticated) ludwigsburgalpin endpoints.

Mirrors the public ``TerminForm`` submission in the former ``ludwigsburgalpin.views.index``:
anyone may propose an event (``Termin``) via the section's website. The routes
take ``auth=None``; the submission gets the checks the form gave it -- the
choices, the minimum numbers, the lengths and the address format of the model's
fields -- and ``/enums`` serves the choice lists the form's selects are built
from.

The legacy ``published`` view only renders a static confirmation page — it
exposes no queryset — so there is no public event-list endpoint to mirror.
"""

from contrib.api.throttling import PUBLIC_FORM_THROTTLES
from ludwigsburgalpin.models import Termin
from ninja import Router

from .choices import termin_choice_options
from .schemas import TerminEnumChoice
from .schemas import TerminOut
from .schemas import TerminSubmit

router = Router()

# Required on the model, but optional on the public form, which left them to
# whoever reviews the submission.
FORM_OPTIONAL = ("responsible", "email")


@router.get("/enums", auth=None, response=dict[str, list[TerminEnumChoice]])
def public_termin_enums(request):
    """Choice options for the submission form, mirroring the authenticated ``/enums``.

    The legacy ``TerminForm`` rendered these selects server-side for anonymous
    visitors, so the SPA needs the same lists without a bearer token; they are
    model metadata, not data about anyone.
    """
    return termin_choice_options()


@router.post("/termine", auth=None, response={201: TerminOut}, throttle=PUBLIC_FORM_THROTTLES)
def submit_termin(request, payload: TerminSubmit):
    """Create a Termin from a public submission (mirrors the ``TerminForm`` view).

    ``TerminForm`` checked every field against the model's: one of its choices,
    the minimum of a number, the length of a text and the format of the
    address. ``clean_fields`` runs those checks; a field the form had optional
    is only checked when it is given.
    """
    data = payload.dict()
    termin = Termin(**data)
    termin.clean_fields(exclude=[name for name in FORM_OPTIONAL if not data[name]])
    termin.save()
    return 201, termin
