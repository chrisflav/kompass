from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from mailer.mailutils import flow_link
from members.models import ExcursionInvitation
from members.models import ExcursionRegistrationSettings
from members.models import Freizeit
from members.models import Member

REGISTRATION_PATH = "/freizeit/anmelden"


class Command(BaseCommand):
    help = (
        "Invite members to register for an excursion by a personal link, for a trial run. "
        "Opens the excursion's registration and prints one link per member; it sends no mail. "
        "The excursion's own leaders are skipped: they are on it already."
    )

    def add_arguments(self, parser):
        parser.add_argument("excursion", type=int, help="The id of the excursion")
        parser.add_argument("members", type=int, nargs="+", help="The ids of the members")
        parser.add_argument("--question", help="The prompt of the free-text answer")
        parser.add_argument("--capacity", type=int, help="The maximum number of participants")
        parser.add_argument(
            "--deadline",
            help="The registration deadline (ISO 8601), default the excursion's begin, "
            "at the latest its end",
        )

    def handle(self, *args, **options):
        try:
            excursion = Freizeit.objects.get(pk=options["excursion"])
        except Freizeit.DoesNotExist:
            raise CommandError("There is no excursion {}.".format(options["excursion"]))
        members = Member.objects.filter(pk__in=options["members"])
        missing = set(options["members"]) - {member.pk for member in members}
        if missing:
            raise CommandError("There are no members {}.".format(sorted(missing)))
        leaders = set(excursion.jugendleiter.values_list("pk", flat=True))
        with transaction.atomic():
            registration = self._open(excursion, options)
            for member in members.order_by("pk"):
                if member.pk in leaders:
                    self.stdout.write("{} (leader): skipped".format(member.name))
                    continue
                invitation, created = ExcursionInvitation.objects.get_or_create(
                    excursion=excursion, member=member
                )
                state = "new" if created else invitation.status
                link = flow_link(REGISTRATION_PATH, invitation.key)
                self.stdout.write("{} ({}): {}".format(member.name, state, link))
        self.stdout.write(
            "Registration is open until {:%Y-%m-%d %H:%M}.".format(
                registration.effective_deadline()
            )
        )

    def _open(self, excursion, options):
        registration, _ = ExcursionRegistrationSettings.objects.get_or_create(excursion=excursion)
        registration.open = True
        if options["question"] is not None:
            registration.question = options["question"]
        if options["capacity"] is not None:
            registration.capacity = options["capacity"]
        if options["deadline"] is not None:
            deadline = parse_datetime(options["deadline"])
            if deadline is None:
                raise CommandError("The deadline is not a date and time.")
            if timezone.is_naive(deadline):
                deadline = timezone.make_aware(deadline)
            registration.deadline = deadline
        try:
            registration.full_clean()
        except ValidationError as error:
            raise CommandError("; ".join(error.messages))
        registration.save()
        return registration
