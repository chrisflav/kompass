"""A section of realistic size, for profiling and benchmarking.

:func:`seed` fills an empty database with roughly what a large section has
after two years of use: at ``scale=1`` 1500 members in 40 groups, 300
excursions with their participant lists, a statement with bills for most of
them, 5000 messages, 800 pieces of material and the posts of the website. Every
row is made through the real models (and, for the finance figures, the real
rules), so the database looks like one the app wrote itself.

The data is deterministic: the same ``scale``, ``seed`` and ``today`` give the
same rows. Dates are laid out around ``today`` so that the "upcoming" and
"recent" views have something to show.

It also creates the three accounts the benchmark signs in as
(:data:`USERS`): a superuser, an office account holding the permissions of
the section's office, and a youth leader who leads two groups and has only the
rights a youth leader is given.

Not for production use: :mod:`test_data.management.commands.seed_benchmark`
refuses to run outside debug mode.
"""

import datetime
import random
import time
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import Group as AuthGroup
from django.contrib.auth.models import Permission
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.utils import timezone
from equipment.models import Loan
from equipment.models import LoanLine
from equipment.models import Location
from equipment.models import Part
from equipment.models import ProductType
from equipment.models import Reservation
from equipment.models import ReservedPart
from feedback.models import Feedback
from finance.models import Bill
from finance.models import Ledger
from finance.models import Statement
from ludwigsburgalpin.models import Termin
from mailer.models import EmailAddress
from mailer.models import Message
from members.models import ActivityCategory
from members.models import EmergencyContact
from members.models import Freizeit
from members.models import Group
from members.models import Intervention
from members.models import Klettertreff
from members.models import KlettertreffAttendee
from members.models import LJPProposal
from members.models import Member
from members.models import MemberNoteList
from members.models import MemberTraining
from members.models import MemberWaitingList
from members.models import NewMemberOnList
from members.models import PermissionGroup
from members.models import PermissionMember
from members.models import TrainingCategory
from startpage.models import Post
from startpage.models import Section

#: The sizes at ``scale=1``.
SIZES = {
    "members": 1500,
    "groups": 40,
    "excursions": 300,
    "statements": 300,
    "messages": 5000,
    "parts": 800,
    "posts": 300,
    "waiters": 200,
    "registrations": 60,
    "trainings": 600,
    "klettertreffs": 400,
    "note_lists": 30,
    "feedback": 80,
    "termine": 100,
    "reservations": 120,
    "loans": 80,
}

#: The accounts the benchmark signs in as, by role.
USERS = {
    "superuser": "bench-admin",
    "office": "bench-office",
    "youth_leader": "bench-leader",
}

#: The apps whose permissions the office account holds, all of them.
OFFICE_APPS = (
    "members",
    "finance",
    "mailer",
    "equipment",
    "material",
    "startpage",
    "feedback",
    "ludwigsburgalpin",
)

#: What a youth leader may do beyond the groups they lead: open excursions,
#: record trainings and write messages.
YOUTH_LEADER_PERMISSIONS = (
    ("members", "add_global_freizeit"),
    ("members", "add_global_membertraining"),
    ("mailer", "add_global_message"),
)

PRENAMES = (
    "Anna Ben Clara David Emma Felix Greta Hannes Ida Jonas Klara Lukas Mia Noah Olga Paul "
    "Rosa Simon Tara Uwe Vera Wim Xenia Yann Zoe Lea Max Nele Tim Lina"
).split()
LASTNAMES = (
    "Müller Schmidt Schneider Fischer Weber Meyer Wagner Becker Schulz Hoffmann Koch Richter "
    "Klein Wolf Neumann Schwarz Zimmermann Braun Krüger Hofmann Hartmann Lange Werner Krause"
).split()
PLACES = (
    "Dahn Pfalz Zillertal Allgäu Frankenjura Schwarzwald Elbsandstein Ötztal Stubai Bregenz "
    "Chamonix Arco Finale Kochel Garmisch Oberstdorf"
).split()


def _scaled(scale, key, minimum=1):
    return max(minimum, round(SIZES[key] * scale))


class _Seeder:
    def __init__(self, scale, seed, today, stdout=None):
        self.scale = scale
        self.random = random.Random(seed)
        self.today = today
        self.now = timezone.make_aware(datetime.datetime.combine(today, datetime.time(10)))
        self.stdout = stdout
        self.domain = settings.TEST_DATA_RECIPIENT_DOMAIN

    def n(self, key, minimum=1):
        return _scaled(self.scale, key, minimum)

    def log(self, text):
        if self.stdout is not None:
            self.stdout.write(text)

    def days(self, low, high):
        return datetime.timedelta(days=self.random.randint(low, high))

    # --- members ----------------------------------------------------------

    def groups(self):
        self.youth_leader_group = Group.objects.create(
            name=settings.YOUTH_LEADER_GROUP, description="Ausgebildete Jugendleiter*innen"
        )
        self.all_groups = []
        for i in range(self.n("groups", minimum=3)):
            year = 2005 + i % 15
            self.all_groups.append(
                Group.objects.create(
                    name="Gruppe {:02d}".format(i + 1),
                    description="Jugendgruppe {}".format(i + 1),
                    show_website=i % 3 != 0,
                    year_from=year,
                    year_to=year + 3,
                    weekday=i % 7,
                    start_time=datetime.time(17),
                    end_time=datetime.time(19),
                )
            )

    def member(self, i, **extra):
        prename = PRENAMES[i % len(PRENAMES)]
        lastname = "{}{}".format(LASTNAMES[(i // len(PRENAMES)) % len(LASTNAMES)], i)[:20]
        fields = dict(
            prename=prename,
            lastname=lastname,
            email="m{}@{}".format(i, self.domain),
            birth_date=datetime.date(1995, 1, 1) + self.days(0, 365 * 18),
            gender=i % 3,
            street="Hauptstraße {}".format(i % 200 + 1),
            plz="69{:03d}".format(i % 1000),
            town=PLACES[i % len(PLACES)],
            phone_number="+49 6221 {:06d}".format(i),
            join_date=self.today - self.days(30, 365 * 8),
            dav_badge_no="114/00/{:06d}".format(i),
            allergies="Nüsse" if i % 17 == 0 else "",
            gets_newsletter=i % 4 != 0,
        )
        fields.update(extra)
        return Member.all_objects.create(**fields)

    def members(self):
        self.all_members = []
        for i in range(self.n("members", minimum=10)):
            member = self.member(i)
            groups = [self.all_groups[i % len(self.all_groups)]]
            if i % 5 == 0:
                groups.append(self.all_groups[(i * 7 + 3) % len(self.all_groups)])
            member.group.set(groups)
            member._seed_groups = groups
            EmergencyContact.objects.create(
                member=member,
                prename="Elternteil",
                lastname=member.lastname,
                email="e{}@{}".format(i, self.domain),
                phone_number="+49 170 {:07d}".format(i),
            )
            self.all_members.append(member)
        # Every 15th member is a youth leader; each group gets two of them.
        self.leaders = self.all_members[::15]
        for leader in self.leaders:
            leader.group.add(self.youth_leader_group)
        for i, group in enumerate(self.all_groups):
            group.leiters.set(
                [
                    self.leaders[(2 * i) % len(self.leaders)],
                    self.leaders[(2 * i + 1) % len(self.leaders)],
                ]
            )
        start = len(self.all_members)
        for i in range(self.n("registrations")):
            registration = self.member(start + i, confirmed=False)
            registration.group.set([self.all_groups[i % len(self.all_groups)]])

    def permissions(self):
        """The section's member rights: youth leaders list everybody, see their groups."""
        jl = PermissionGroup.objects.create(group=self.youth_leader_group)
        jl.list_groups.set(self.all_groups)
        for leader in self.leaders:
            led = list(Group.objects.filter(leiters=leader))
            pm = PermissionMember.objects.create(member=leader)
            pm.view_groups.set(led)
            pm.change_groups.set(led)

    def waiters(self):
        for i in range(self.n("waiters")):
            MemberWaitingList.objects.create(
                prename=PRENAMES[i % len(PRENAMES)],
                lastname="Warte{}".format(i),
                email="w{}@{}".format(i, self.domain),
                birth_date=datetime.date(2010, 1, 1) + self.days(0, 365 * 5),
                gender=i % 3,
                application_text="Ich möchte gern klettern.",
            )

    def trainings(self):
        categories = [
            TrainingCategory.objects.create(name=name, permission_needed=i == 0)
            for i, name in enumerate(["Grundausbildung", "Fortbildung", "Erste Hilfe"])
        ]
        for i in range(self.n("trainings")):
            MemberTraining.objects.create(
                member=self.leaders[i % len(self.leaders)],
                title="Fortbildung {}".format(i),
                date=self.today - self.days(0, 730),
                category=categories[i % len(categories)],
                participated=True,
                passed=i % 7 != 0,
            )

    # --- activities -------------------------------------------------------

    def activities(self):
        self.activity_categories = [
            ActivityCategory.objects.create(name=name, ljp_category=name, description=name)
            for name in ("Klettern", "Bergsteigen", "Winter", "Theorie")
        ]

    def excursions(self):
        self.all_excursions = []
        ct = ContentType.objects.get_for_model(Freizeit)
        lists = []
        count = self.n("excursions", minimum=3)
        for i in range(count):
            # Spread over the last two years, a tenth in the coming months.
            offset = int((i / count) * 790) - 700
            begin = self.now + datetime.timedelta(days=offset)
            group = self.all_groups[i % len(self.all_groups)]
            excursion = Freizeit.objects.create(
                name="Ausfahrt {} {}".format(PLACES[i % len(PLACES)], i)[:50],
                place=PLACES[i % len(PLACES)],
                postcode="{:05d}".format(10000 + i),
                destination=PLACES[(i + 3) % len(PLACES)],
                date=begin,
                end=begin + self.days(0, 6),
                description="Gemeinsame Tour der {}".format(group.name),
                tour_type=i % 3,
                tour_approach=i % 3,
                kilometers_traveled=self.random.randint(0, 600),
                difficulty=1 + i % 3,
                approved=offset < 0,
            )
            excursion.groups.set([group])
            excursion.jugendleiter.set(list(group.leiters.all()))
            excursion.activity.set([self.activity_categories[i % len(self.activity_categories)]])
            members = [m for m in self.all_members if group in m._seed_groups]
            participants = self.random.sample(
                members, min(len(members), self.random.randint(15, 40))
            )
            for member in list(group.leiters.all()) + participants:
                lists.append(
                    NewMemberOnList(member=member, content_type=ct, object_id=excursion.pk)
                )
            self.all_excursions.append(excursion)
        NewMemberOnList.objects.bulk_create(lists, ignore_conflicts=True)

    def ljp(self):
        for i, excursion in enumerate(self.all_excursions[::10]):
            proposal = LJPProposal.objects.create(
                title="Seminar {}".format(i)[:30], excursion=excursion
            )
            for day in range(2):
                Intervention.objects.create(
                    ljp_proposal=proposal,
                    date_start=excursion.date + datetime.timedelta(days=day),
                    duration=Decimal("3.5"),
                    activity="Sicherungstechnik",
                )

    def klettertreffs(self):
        attendees = []
        for i in range(self.n("klettertreffs")):
            group = self.all_groups[i % len(self.all_groups)]
            kt = Klettertreff.objects.create(
                date=self.today - datetime.timedelta(days=7 * (i // len(self.all_groups))),
                location="Halle",
                topic="Training {}".format(i),
                group=group,
            )
            kt.jugendleiter.set(list(group.leiters.all()))
            for member in [m for m in self.all_members if group in m._seed_groups][:12]:
                attendees.append(KlettertreffAttendee(member=member, klettertreff=kt))
        KlettertreffAttendee.objects.bulk_create(attendees)

    def note_lists(self):
        ct = ContentType.objects.get_for_model(MemberNoteList)
        lists = []
        for i in range(self.n("note_lists")):
            note_list = MemberNoteList.objects.create(title="Liste {}".format(i))
            for member in self.random.sample(self.all_members, min(30, len(self.all_members))):
                lists.append(
                    NewMemberOnList(member=member, content_type=ct, object_id=note_list.pk)
                )
        NewMemberOnList.objects.bulk_create(lists)

    # --- finance ----------------------------------------------------------

    def statements(self):
        self.ledgers = [Ledger.objects.create(name=name) for name in ("Jugend", "Ausfahrten")]
        office = Member.objects.get(user__username=USERS["office"])
        count = min(self.n("statements", minimum=3), len(self.all_excursions))
        for i, excursion in enumerate(self.all_excursions[:count]):
            leaders = list(excursion.jugendleiter.all())
            statement = Statement.objects.create(
                short_description="Abrechnung {}".format(i)[:30],
                explanation="Kosten der Ausfahrt",
                excursion=excursion,
                created_by=leaders[0],
            )
            statement.inputs = {
                "night_cost": "15.00",
                "allowance_to": sorted(m.pk for m in leaders),
                "subsidy_to": leaders[0].pk,
                "ljp_to": None,
            }
            statement.save()
            for b in range(self.random.randint(2, 6)):
                Bill.objects.create(
                    statement=statement,
                    short_description="Beleg {}".format(b),
                    explanation="Fahrt und Unterkunft",
                    amount=Decimal(self.random.randint(1000, 30000)) / 100,
                    paid_by=leaders[b % len(leaders)],
                    costs_covered=True,
                )
            # Older statements are handed in and most of them paid out.
            if excursion.date > self.now - datetime.timedelta(days=60):
                continue
            statement.submit(submitter=leaders[0])
            if i % 4 == 0 or not statement.generate_transactions():
                continue
            for k, trans in enumerate(statement.transaction_set.all()):
                trans.ledger = self.ledgers[k % len(self.ledgers)]
                trans.save()
            statement.confirm(confirmer=office)

    # --- mail, material, website ------------------------------------------

    def email_addresses(self):
        for group in self.all_groups:
            address = EmailAddress.objects.create(name=group.name.lower().replace(" ", ""))
            address.to_groups.set([group])

    def messages(self):
        count = self.n("messages", minimum=3)
        authors = self.leaders
        for i in range(count):
            msg = Message.objects.create(
                subject="Info {}".format(i)[:50],
                content="Hallo zusammen,\n\nbis bald!\n" * 5,
                sent=True,
                created_by=authors[i % len(authors)],
            )
            if i % 3 == 0:
                msg.to_members.set(self.random.sample(self.all_members, 5))
            else:
                msg.to_groups.set([self.all_groups[i % len(self.all_groups)]])
            created = self.now - datetime.timedelta(minutes=int(((count - i) / count) * 730 * 1440))
            Message.objects.filter(pk=msg.pk).update(created_at=created)

    def material(self):
        locations = [Location.objects.create(name=name) for name in ("Lager", "Halle", "Büro")]
        types = []
        for i, name in enumerate(("Seil", "Gurt", "Helm", "Karabiner", "Expressset", "Schuhe")):
            for v in range(5):
                types.append(
                    ProductType.objects.create(
                        name="{} Modell {}".format(name, v),
                        manufacturer="Hersteller {}".format(v),
                        is_psa=i < 4,
                        inspection_interval_days=365,
                    )
                )
        parts = []
        for i in range(self.n("parts", minimum=3)):
            ptype = types[i % len(types)]
            parts.append(
                Part.objects.create(
                    product_type=ptype,
                    group=self.all_groups[i % len(self.all_groups)] if i % 4 == 0 else None,
                    psa_id="PSA-{:05d}".format(i) if ptype.is_psa else None,
                    serial_number="SN{:06d}".format(i),
                    buy_date=self.today - self.days(0, 3000),
                    home_location=locations[i % len(locations)],
                    location=locations[i % len(locations)],
                )
            )
        office = Member.objects.get(user__username=USERS["office"])
        for i in range(self.n("reservations")):
            start = self.today + datetime.timedelta(days=i % 120 - 60)
            reservation = Reservation.objects.create(
                borrower=self.leaders[i % len(self.leaders)],
                start=start,
                end=start + datetime.timedelta(days=3),
                status=Reservation.CONFIRMED if start >= self.today else Reservation.FULFILLED,
                created_by=office,
            )
            for part in parts[i * 3 % len(parts) :][:3]:
                ReservedPart.objects.create(reservation=reservation, part=part)
        for i in range(self.n("loans")):
            borrower = self.leaders[i % len(self.leaders)]
            loan = Loan.objects.create(
                borrower=borrower,
                due=self.today + datetime.timedelta(days=i % 30 - 10),
                created_by=office,
            )
            for part in parts[(i * 5 + 1) % len(parts) :][:4]:
                returned = self.now if i % 2 else None
                LoanLine.objects.create(loan=loan, part=part, returned_at=returned)
                if returned is None:
                    Part.objects.filter(pk=part.pk).update(holder=borrower, location=None)

    def website(self):
        sections = [
            Section.objects.create(title="Aktuelles", urlname=settings.RECENT_SECTION),
            Section.objects.create(title="Berichte", urlname=settings.REPORTS_SECTION),
            Section.objects.create(title="Verein", urlname="verein"),
        ]
        for i in range(self.n("posts")):
            post = Post.objects.create(
                title="Bericht {}".format(i),
                urlname="bericht-{}".format(i),
                date=self.today - datetime.timedelta(days=i * 2),
                website_text="## Bericht\n\nEin **schöner** Tag am Fels.\n" * 4,
                section=sections[i % len(sections)],
                detailed=i % 2 == 0,
            )
            post.groups.set([self.all_groups[i % len(self.all_groups)]])
        for i in range(self.n("termine")):
            Termin.objects.create(
                title="Termin {}".format(i),
                start_date=self.today + datetime.timedelta(days=i),
                end_date=self.today + datetime.timedelta(days=i + 1),
                group="ASG",
                responsible="Leitung",
                email="t{}@{}".format(i, self.domain),
                category="WAN",
                condition="mittel",
                technik="mittel",
                saison="ganzjährig",
                eventart="Einzeltermin",
                klassifizierung="Gemeinschaftstour",
            )
        users = list(Member.objects.filter(user__username__in=USERS.values()))
        for i in range(self.n("feedback")):
            Feedback.objects.create(
                message="Rückmeldung {}\nDetails".format(i),
                submitted_by=users[i % len(users)],
                page_url="/kompass/members",
            )

    # --- accounts ---------------------------------------------------------

    def users(self):
        """The superuser, the office account and a youth leader, each with a member."""
        admin = User.objects.create_superuser(USERS["superuser"], password="bench")
        office = User.objects.create_user(USERS["office"], password="bench", is_staff=True)
        office_group = AuthGroup.objects.create(name="Geschäftsstelle")
        office_group.permissions.set(
            Permission.objects.filter(content_type__app_label__in=OFFICE_APPS)
        )
        office.groups.add(office_group)
        leader = User.objects.create_user(USERS["youth_leader"], password="bench", is_staff=True)
        for app_label, codename in YOUTH_LEADER_PERMISSIONS:
            leader.user_permissions.add(
                Permission.objects.get(content_type__app_label=app_label, codename=codename)
            )
        start = len(self.all_members) + self.n("registrations") + 10
        for k, user in enumerate((admin, office)):
            member = self.member(start + k, prename="Bench", lastname=user.username[:20])
            member.user = user
            member.save()
        # The youth leader is one of the members who lead groups already.
        leader_member = self.leaders[0]
        leader_member.user = leader
        leader_member.save()

    def run(self):
        steps = [
            ("groups", self.groups),
            ("members", self.members),
            ("permissions", self.permissions),
            ("users", self.users),
            ("waiters", self.waiters),
            ("trainings", self.trainings),
            ("activities", self.activities),
            ("excursions", self.excursions),
            ("ljp", self.ljp),
            ("klettertreffs", self.klettertreffs),
            ("note lists", self.note_lists),
            ("statements", self.statements),
            ("email addresses", self.email_addresses),
            ("messages", self.messages),
            ("material", self.material),
            ("website", self.website),
        ]
        for name, step in steps:
            started = time.monotonic()
            with transaction.atomic():
                step()
            self.log("Seeded {} ({:.1f} s)".format(name, time.monotonic() - started))
