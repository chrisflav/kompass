"""A shared default template for excursion invitations (#120).

Leaders invite members to register for an excursion with a template of the
kind ``excursion_invitation``; this one is used when they choose none. The
office may edit it like any shared template. Removing the migration deletes it
only while no message was made from it and it was not changed.
"""

from django.db import migrations

NAME = "Einladung zur Ausfahrt"
SUBJECT = "Anmeldung: {excursion}"
BODY = """Hallo {prename},

wir laden dich herzlich zu unserer Ausfahrt {excursion} ein:

Ort: {place}
Beginn: {begin}
Ende: {end}
Leitung: {leaders}

Über deinen persönlichen Link kannst du dich bis {registration_deadline} anmelden
oder absagen:

{registration_link}

Der Link gilt nur für dich. Bis zur Anmeldefrist kannst du deine Antwort dort
jederzeit ändern. Fragen beantworten wir gerne, antworte einfach auf diese Mail.

Viele Grüße
{leaders}
"""


def create_template(apps, schema_editor):
    MailTemplate = apps.get_model("mailer", "MailTemplate")
    MailTemplate.objects.get_or_create(
        name=NAME,
        context_kind="excursion_invitation",
        shared=True,
        defaults={"subject": SUBJECT, "body": BODY},
    )


def remove_template(apps, schema_editor):
    MailTemplate = apps.get_model("mailer", "MailTemplate")
    MailTemplate.objects.filter(
        name=NAME,
        context_kind="excursion_invitation",
        subject=SUBJECT,
        body=BODY,
        messages__isnull=True,
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("mailer", "0016_message_personalised"),
    ]

    operations = [
        migrations.RunPython(create_template, remove_template),
    ]
