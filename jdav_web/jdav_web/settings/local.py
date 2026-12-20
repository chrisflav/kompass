# ruff: noqa F821

# contact data

SEKTION = get_var("section", "name", default="Heyo")
# The DAV section this local group belongs to ("Schwaben" reads as "Sektion
# Schwaben, Ortsgruppe <name>" in the imprint). Empty where the group is the
# section itself, in which case the imprint simply omits the line.
SEKTION_DAV = get_var("section", "dav_section", default="")
SEKTION_STREET = get_var("section", "street", default="Street")
SEKTION_TOWN = get_var("section", "town", default="12345 Town")
SEKTION_TELEPHONE = get_var("section", "telephone", default="0123456789")
SEKTION_TELEFAX = get_var("section", "telefax", default=SEKTION_TELEPHONE)
SEKTION_CONTACT_MAIL = get_var("section", "contact_mail", default="info@example.org")
SEKTION_BOARD_MAIL = get_var("section", "board_mail", default=SEKTION_CONTACT_MAIL)
SEKTION_CRISIS_INTERVENTION_MAIL = get_var(
    "section", "crisis_intervention_mail", default=SEKTION_BOARD_MAIL
)
SEKTION_FINANCE_MAIL = get_var("section", "finance_mail", default=SEKTION_CONTACT_MAIL)
SEKTION_IBAN = get_var("section", "iban", default="Foo 123")
SEKTION_ACCOUNT_HOLDER = get_var("section", "account_holder", default="Foo")

# Where the section sits, read out as a bearing in the website's hero. Both
# have to be configured for the readout to appear at all.
SEKTION_LATITUDE = get_var("section", "latitude", default=None)
SEKTION_LONGITUDE = get_var("section", "longitude", default=None)

# The start every DAV membership number of the section has, e.g. "114/": the
# forms prefill it and refuse a new number that does not start with it. Empty
# turns the check off.
SEKTION_DAV_NUMBER_PREFIX = get_var("section", "dav_number_prefix", default="")
# Where a member's new DAV membership number is sent for the section's office
# to confirm, and for how many days the confirmation link works. Empty sends
# no such requests.
SEKTION_DAV_CONFIRMATION_MAIL = get_var("section", "dav_confirmation_mail", default="")
SEKTION_DAV_CONFIRMATION_DAYS = get_var("section", "dav_confirmation_days", default=30)

RESPONSIBLE_MAIL = get_var("section", "responsible_mail", default="foo@example.org")
DIGITAL_MAIL = get_var("section", "digital_mail", default="bar@example.org")

# LJP

LJP_CONTRIBUTION_PER_DAY = get_var("LJP", "contribution_per_day", default=25)
LJP_TAX = get_var("LJP", "tax", default=0)

# echo

# used to generate the personalized echo password
ECHO_PASSWORD_BIRTHDATE_FORMAT = get_var("echo", "password_birthdate_format", default="%d.%m.%Y")
# grace period in days after which echo keys expire
ECHO_GRACE_PERIOD = get_var("echo", "grace_period", default=30)
# wrong passwords after which an echo key is locked until a new one is sent
ECHO_MAX_PASSWORD_FAILURES = get_var("echo", "max_password_failures", default=10)

# Waiting list configuration parameters, all numbers are in days

GRACE_PERIOD_WAITING_CONFIRMATION = get_var("waitinglist", "grace_period_confirmation", default=30)
WAITING_CONFIRMATION_FREQUENCY = get_var("waitinglist", "confirmation_frequency", default=90)
CONFIRMATION_REMINDER_FREQUENCY = get_var(
    "waitinglist", "confirmation_reminder_frequency", default=30
)
MAX_REMINDER_COUNT = get_var("waitinglist", "max_reminder_count", default=3)

# Times of day of the periodic tasks whose beat entries ``migrate`` keeps (members.schedules),
# as "HH:MM"; "" switches the task off.
WAITING_CONFIRMATION_TIME = get_var("schedules", "waiting_confirmation", default="10:00")
CRISIS_INTERVENTION_NOTIFICATION_TIME = get_var(
    "schedules", "crisis_intervention_notification", default="10:00"
)
ANONYMISED_SNAPSHOTS_TIME = get_var("schedules", "anonymised_snapshots", default="00:00")

# misc

# the name of the youth leader group
YOUTH_LEADER_GROUP = get_var("misc", "youth_leader_group", default="Jugendleiter")

# expiry duration of a good conduct certificate in months
MAX_AGE_GOOD_CONDUCT_CERTIFICATE_MONTHS = get_var(
    "misc", "max_age_good_conduct_certificate_months", default=24
)
# accepted email domains for inviting users
ALLOWED_EMAIL_DOMAINS_FOR_INVITE_AS_USER = get_var(
    "misc", "allowed_email_domains_for_invite_as_user", default=["example.org"]
)
# send all mails from the assocation's contact mail or from personal association mails
SEND_FROM_ASSOCIATION_EMAIL = get_var("misc", "send_from_association_email", default=False)
# domain for association email and generated urls
DOMAIN = get_var("misc", "domain", default="example.org")

GROUP_CHECKLIST_N_WEEKS = get_var("misc", "group_checklist_n_weeks", default=18)
GROUP_CHECKLIST_N_MEMBERS = get_var("misc", "group_checklist_n_members", default=20)
GROUP_CHECKLIST_TEXT = get_var(
    "misc",
    "group_checklist_text",
    default="""Anwesende Jugendleitende und Teilnehmende werden mit einem
Kreuz ($\\times$) markiert und die ausgefüllte Liste zum Anfang der Gruppenstunde an der Kasse
abgegeben. Zum Ende wird sie wieder abgeholt. Wenn die Punkte auf einer Karte fast aufgebraucht
sind, notiert die Kasse die verbliebenen Eintritte (3, 2, 1) unter dem Kreuz.""",
)

# finance

ALLOWANCE_PER_DAY = get_var("finance", "allowance_per_day", default=22)
MAX_NIGHT_COST = get_var("finance", "max_night_cost", default=11)

EXCURSION_ORG_FEE = get_var("finance", "org_fee", default=10)

AID_PER_KM_TRAIN = get_var("finance", "aid_per_km_train", default=0.15)
AID_PER_KM_CAR = get_var("finance", "aid_per_km_car", default=0.10)

# The section's own finance rules: a package directory under
# KOMPASS_CONFIG_DIR_PATH, beside settings.toml. Unset means the reference
# ruleset that ships in the image, which is Heidelberg's policy. The numbers
# above are what a *new* ruleset version is imported with; once a version is
# stored, each statement is settled with the numbers of the version it was
# created under, and changing one of the settings above means importing a new
# version rather than moving what has already been settled.
FINANCE_RULESET = get_var("finance", "ruleset", default="")
# Minutes between automatic re-imports of that package, or 0 for none. An
# unchanged package hashes to the version already stored, so a poll is cheap.
FINANCE_RULESET_POLL_MINUTES = get_var("finance", "ruleset_poll_minutes", default=0)
# Hours between runs of `verifyrulesets`, which re-hashes every stored version
# and replays a sample of settled statements. It is the detector behind the
# store's immutability — the model refuses the ordinary edit, this notices the
# ones it cannot refuse — so 0 (off) means trusting the database alone.
FINANCE_VERIFY_HOURS = get_var("finance", "verify_hours", default=24)
# Days after an excursion's end on which its leaders are reminded that its
# statement is missing or not yet handed in, and between two such reminders;
# 0 turns the reminders off. At most `statement_reminder_count` go out per
# excursion, and only excursions that ended within that many intervals are
# looked at, so turning it on does not mail about every old excursion.
FINANCE_STATEMENT_REMINDER_DAYS = get_var("finance", "statement_reminder_days", default=14)
FINANCE_STATEMENT_REMINDER_COUNT = get_var("finance", "statement_reminder_count", default=3)

# Days before a material reservation starts on which the holders of its pieces
# are asked to bring them back. From the last of these days on they are asked
# daily, until the reservation is picked up.
MATERIAL_HOLDER_NOTICE_DAYS = get_var("material", "holder_notice_days", default=[7, 2])
# Days before its next inspection is due from which the member holding a PSA
# piece is asked to hand it in for the inspection, and the days after which an
# unanswered request is repeated (0: ask only once per holder).
MATERIAL_INSPECTION_REMINDER_DAYS = get_var("material", "inspection_reminder_days", default=30)
MATERIAL_INSPECTION_REMINDER_REPEAT_DAYS = get_var(
    "material", "inspection_reminder_repeat_days", default=7
)

# links

REGISTRATION_FORM_DOWNLOAD_LINK = get_var(
    "links", "registration_form", default="https://startpage.com"
)

# startpage

STARTPAGE_REDIRECT_URL = get_var("startpage", "redirect_url", default="")
ROOT_SECTION = get_var("startpage", "root_section", default="about")
RECENT_SECTION = get_var("startpage", "recent_section", default="recent")
REPORTS_SECTION = get_var("startpage", "reports_section", default="reports")
# How long the public website's API answers are kept (and may be kept by
# browsers and proxies), in seconds. 0 turns the cache off.
PUBLIC_API_CACHE_SECONDS = int(get_var("startpage", "public_cache_seconds", default=60))

# testing

TEST_MAIL = get_var("testing", "mail", default="test@localhost")

# test data

TEST_DATA_RECIPIENT_DOMAIN = get_var("test_data", "recipient_domain", default="jdav-town.de")
