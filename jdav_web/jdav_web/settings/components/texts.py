# ruff: noqa F821

# mail texts

CONFIRM_MAIL_TEXT = get_text(
    "confirm_mail",
    default="""Hallo {{name}},

du hast bei der JDAV {SEKTION} eine E-Mail Adresse hinterlegt. Da bei uns alle Kommunikation
per Email funktioniert, brauchen wir eine Bestätigung {{whattoconfirm}}. Dazu klicke bitte einfach auf
folgenden Link:

{{link}}

Viele Grüße
Deine JDAV {SEKTION}""".format(SEKTION=SEKTION),
)

NEW_UNCONFIRMED_REGISTRATION = get_text(
    "new_unconfirmed_registration",
    default="""Hallo {name},

für deine Gruppe {group} liegt eine neue unbestätigte Reservierung vor. Die Person hat bereits ihre
E-Mailadressen bestätigt und ihr Anmeldeformular hochgeladen. Bitte prüfe die Registrierung eingehend und
bestätige falls möglich. Zu der Registrierung kommst du hier:

{link}

Viele Grüße
Dein KOMPASS""",
)

EXCURSION_PARTICIPANT_REGISTERED = get_text(
    "excursion_participant_registered",
    default="""Hallo {prename},

bei der Anmeldung zur Ausfahrt {excursion} gibt es Neues: {participant} – {status}.

Zur Ausfahrt kommst du hier:

{link}

Viele Grüße
Dein KOMPASS""",
)

GROUP_INVITATION_LEFT_WAITINGLIST = get_text(
    "group_invitation_left_waitinglist",
    default="""Hallo {name},

der*die kürzlich zu einer Schnupperstunde für die Gruppe {group} eingeladene Wartende {waiter}
hat die Warteliste verlassen.

Viele Grüße
Dein KOMPASS""",
)

GROUP_INVITATION_REJECTED = get_text(
    "group_invitation_rejected",
    default="""Hallo {name},

{waiter} hat die Einladung zu einer Schnupperstunde bei der Gruppe {group} abgelehnt, ist
aber weiterhin auf der Warteliste.

Viele Grüße
Dein KOMPASS""",
)


GROUP_INVITATION_CONFIRMED_TEXT = get_text(
    "group_invitation_confirmed",
    default="""Hallo {name},

{waiter} hat die Einladung zu einer Schnupperstunde bei der Gruppe {group} angenommen.

Viele Grüße
Dein KOMPASS""",
)

# Notifications of rules on the configurable triggers (notify, #28). Like every
# notification they carry a label and a link, not data.
STATEMENT_SUBMITTED_NOTIFICATION = get_text(
    "statement_submitted_notification",
    default="""Hallo {prename},

die Abrechnung {statement} wurde eingereicht. Du findest sie hier:

{link}

Viele Grüße
Dein KOMPASS""",
)

EXCURSION_CREATED_NOTIFICATION = get_text(
    "excursion_created_notification",
    default="""Hallo {prename},

die Ausfahrt {excursion} wurde angelegt. Du findest sie hier:

{link}

Viele Grüße
Dein KOMPASS""",
)


TRIAL_GROUP_MEETING_CONFIRMED_TEXT = get_text(
    "trial_group_meeting_confirmed",
    default="""Hallo {{name}},

deine Teilnahme an der Schnupperstunde der Gruppe {{group}} wurde erfolgreich bestätigt.
{{timeinfo}}

Für alle weiteren Absprachen, kontaktiere bitte die Jugendleiter*innen der Gruppe
unter {{contact_email}}.

Viele Grüße
Deine JDAV {SEKTION}""".format(SEKTION=SEKTION),
)

GROUP_TIME_AVAILABLE_TEXT = get_text(
    "group_time_available",
    default="""Die Gruppenstunde findet jeden {weekday} von {start_time} bis {end_time} Uhr statt.""",
)

GROUP_TIME_UNAVAILABLE_TEXT = get_text(
    "group_time_unavailable",
    default="""Bitte erfrage die Gruppenzeiten bei der Gruppenleitung ({contact_email}).""",
)

INVITE_TEXT = get_text(
    "invite",
    default="""Hallo {{{{name}}}},

wir haben gute Neuigkeiten für dich. Es ist ein Platz in der Jugendgruppe {{group_name}} {{group_link}}freigeworden.
{{group_time}}

Wenn du an der Schnupperstunde teilnehmen möchtest, bestätige deine Teilnahme bitte unter folgendem Link:

{{{{invitation_confirm_link}}}}

Für alle weiteren Absprachen, kontaktiere bitte die Gruppenleitung ({{contact_email}}).

Wenn du nach der Schnupperstunde beschließt der Gruppe beizutreten, benötigen wir noch ein paar
Informationen und eine schriftliche Anmeldebestätigung von dir. Das kannst du alles über folgenden Link erledigen:

{{{{link}}}}

Du siehst dort auch die Daten, die du bei deiner Eintragung auf die Warteliste angegeben hast. Bitte
überprüfe, ob die Daten noch stimmen und ändere sie bei Bedarf ab.

Falls du zu dem obigen Termin keine Zeit hast oder dich ganz von der Warteliste abmelden möchtest,
lehne bitte diese Einladung unter folgendem Link ab:

{{{{invitation_reject_link}}}}

Bei Fragen, wende dich gerne an {RESPONSIBLE_MAIL}.

Viele Grüße
Deine JDAV {SEKTION}""".format(
        SEKTION=SEKTION,
        RESPONSIBLE_MAIL=RESPONSIBLE_MAIL,
    ),
)


LEAVE_WAITINGLIST_TEXT = get_text(
    "leave_waitinglist",
    default="""Hallo {{name}},

du hast dich erfolgreich von der Warteliste abgemeldet. Falls du zu einem späteren
Zeitpunkt wieder der Warteliste beitreten möchtest, kannst du das über unsere Webseite machen.

Falls du dich nicht selbst abgemeldet hast, wende dich bitte umgehend an {RESPONSIBLE_MAIL}.

Viele Grüße
Deine JDAV {SEKTION}""".format(SEKTION=SEKTION, RESPONSIBLE_MAIL=RESPONSIBLE_MAIL),
)


WAIT_CONFIRMATION_TEXT = get_text(
    "wait_confirmation",
    default="""Hallo {{name}},

leider können wir dir zur Zeit noch keinen Platz in einer Jugendgruppe anbieten. Da wir
sehr viele Interessenten haben und wir möglichst vielen die Möglichkeit bieten möchten, an
einer Jugendgruppe teilhaben zu können, fragen wir regelmäßig alle Personen auf der
Warteliste ab, ob sie noch Interesse haben.

Wenn du weiterhin auf der Warteliste bleiben möchtest, klicke auf den folgenden Link:

{{link}}

Falls du kein Interesse mehr hast, kannst du unter folgendem Link die Warteliste verlassen:

{{leave_link}}

Das ist Erinnerung Nummer {{reminder}} von {{max_reminder_count}}. Nach Erinnerung Nummer {{max_reminder_count}} wirst
du automatisch entfernt.

Viele Grüße
Deine JDAV {SEKTION}""".format(SEKTION=SEKTION),
)


JOIN_WAITINGLIST_CONFIRMATION_TEXT = get_text(
    "join_waitinglist_confirmation",
    default="""Hallo {{name}},

vielen Dank für dein Interesse an einem Platz in einer Jugendgruppe der JDAV {SEKTION}. Du hast dich erfolgreich
für die Warteliste registriert.

Leider ist die Nachfrage nach Jugendgruppenplätzen deutlich höher als unsere Kapazitäten. Daher kann es
mehrere Jahren dauern, bis wir dir einen Platz anbieten können. Damit unsere Warteliste möglichst
aktuell bleibt, werden wir dich in regelmäßigen Abständen per E-Mail bitten, dein Interesse an der Jugendgruppe
zu bestätigen.

Viele Grüße
Deine JDAV {SEKTION}""".format(SEKTION=SEKTION),
)


UNSUBSCRIBE_CONFIRMATION_TEXT = get_text(
    "unsubscribe_confirmation",
    default="""Klicke auf den Link, um dich vom Newsletter der JDAV {SEKTION} abzumelden

{{link}}""".format(SEKTION=SEKTION),
)


ECHO_TEXT = get_text(
    "echo",
    default="""Hallo {{name}},

um unsere Daten auf dem aktuellen Stand zu halten und sicherzugehen, dass du
weiterhin ein Teil unserer Jugendarbeit bleiben möchtest, brauchen wir eine
kurze Bestätigung von dir. Dafür besuche einfach diesen Link:

{{link}}

Dort kannst du deine Daten nach Eingabe eines Passworts überprüfen und ggf. ändern. Dein
Passwort ist dein Geburtsdatum. Wäre dein Geburtsdatum zum Beispiel der 4. Januar 1942,
so wäre dein Passwort: 04.01.1942

Halte bitte deinen DAV Mitgliedsausweis bereit, denn die Angabe deiner DAV Mitgliedsnummer
ist für die Rückmeldung verpflichtend.

Falls du nicht innerhalb von 30 Tagen deine Daten bestätigst, gehen wir davon aus, dass du nicht mehr Teil
unserer Jugendarbeit sein möchtest. Dein Platz wird dann weitervergeben, deine Daten aus unserer Datenbank
gelöscht und du erhälst in Zukunft keine Mails mehr von uns.

Bei Fragen, wende dich gerne an {RESPONSIBLE_MAIL}.

Viele Grüße
Deine JDAV {SEKTION}""".format(SEKTION=SEKTION, RESPONSIBLE_MAIL=RESPONSIBLE_MAIL),
)


PREPEND_INCOMPLETE_REGISTRATION_TEXT = get_text(
    "prepend_incomplete_registration",
    default="""WICHTIGE MITTEILUNG

Deine Anmeldung ist aktuell nicht vollständig. Bitte fülle umgehend das
Anmeldeformular aus und lasse es Deine*r Jugendleiter*in zukommen! Dieses
kannst Du unter folgendem Link herunterladen:

{REGISTRATION_FORM_DOWNLOAD_LINK}

****************

""".format(REGISTRATION_FORM_DOWNLOAD_LINK=REGISTRATION_FORM_DOWNLOAD_LINK),
)


INVITE_AS_USER_TEXT = get_text(
    "invite_as_user",
    default="""Hallo {{name}},

du bist Jugendleiter*in in der Sektion {SEKTION}. Die Verwaltung unserer Jugendgruppen,
Ausfahrten und Finanzen erfolgt in unserer Online Plattform Kompass. Deine Stammdaten sind
dort bereits hinterlegt. Damit du dich auch anmelden kannst, folge bitte dem folgenden Link
und wähle ein Passwort.

{{link}}

Bei Fragen, wende dich gerne an {RESPONSIBLE_MAIL}.

Viele Grüße
Deine JDAV {SEKTION}""".format(SEKTION=SEKTION, RESPONSIBLE_MAIL=RESPONSIBLE_MAIL),
)


PASSWORD_RESET_TEXT = get_text(
    "password_reset",
    default="""Hallo {{name}},

du hast eine Anfrage zum Zurücksetzen deines Passworts für Kompass erhalten. Folge bitte dem
folgenden Link, um ein neues Passwort zu wählen.

{{link}}

Bei Fragen, wende dich gerne an {RESPONSIBLE_MAIL}.

Viele Grüße
Deine JDAV {SEKTION}""".format(SEKTION=SEKTION, RESPONSIBLE_MAIL=RESPONSIBLE_MAIL),
)


TWO_FACTOR_LOCKED_TEXT = get_text(
    "two_factor_locked",
    default="""Hallo {{name}},

für dein Kompass-Konto gab es zu viele fehlgeschlagene Anmelde- oder Bestätigungsversuche.
Die Anmeldung mit zweitem Faktor ist deshalb vorübergehend gesperrt.

Warst du das nicht, ändere bitte so bald wie möglich dein Passwort und wende dich an
{RESPONSIBLE_MAIL}.

Viele Grüße
Deine JDAV {SEKTION}""".format(SEKTION=SEKTION, RESPONSIBLE_MAIL=RESPONSIBLE_MAIL),
)


TWO_FACTOR_REMOVED_TEXT = get_text(
    "two_factor_removed",
    default="""Hallo {{name}},

von deinem Kompass-Konto wurde der zweite Faktor „{{factor}}“ entfernt.

Warst du das nicht, wende dich bitte sofort an {RESPONSIBLE_MAIL}.

Viele Grüße
Deine JDAV {SEKTION}""".format(SEKTION=SEKTION, RESPONSIBLE_MAIL=RESPONSIBLE_MAIL),
)


TWO_FACTOR_ADDED_TEXT = get_text(
    "two_factor_added",
    default="""Hallo {{name}},

zu deinem Kompass-Konto wurde am {{time}} der zweite Faktor „{{factor}}“ hinzugefügt.
{{tokens}}
Warst du das nicht? Wende dich sofort an die Administration: {RESPONSIBLE_MAIL}.

Viele Grüße
Deine JDAV {SEKTION}""".format(SEKTION=SEKTION, RESPONSIBLE_MAIL=RESPONSIBLE_MAIL),
)


TWO_FACTOR_RESET_TEXT = get_text(
    "two_factor_reset",
    default="""Hallo {{name}},

die Zwei-Faktor-Authentifizierung deines Kompass-Kontos wurde zurückgesetzt: Alle zweiten
Faktoren und Wiederherstellungscodes wurden entfernt, und zur Anmeldung genügt wieder dein
Passwort. Richte am besten gleich wieder einen zweiten Faktor ein.

Hast du das nicht veranlasst, wende dich bitte sofort an {RESPONSIBLE_MAIL}.

Viele Grüße
Deine JDAV {SEKTION}""".format(SEKTION=SEKTION, RESPONSIBLE_MAIL=RESPONSIBLE_MAIL),
)


UPLOAD_REGISTRATION_FORM_TEXT = get_text(
    "upload_registration_form",
    default="""Hallo {{name}},

vielen Dank für deine Anmeldung in der JDAV {SEKTION}. Bevor es richtig losgehen kann, brauchen
wir noch die Bestätigung deiner Daten und die Zustimmung zu unseren Teilnahmebedingungen.

Dafür kannst du das für dich vorausgefüllte Anmeldeformular unter folgendem Link herunterladen,
durchlesen und, falls du zustimmst, das unterschriebene Formular wieder dort hochladen.

{{link}}

Bist du noch nicht volljährig? Dann muss eine erziehungsberechtigte Person das Formular unterschreiben.

Bei Fragen, wende dich gerne an {RESPONSIBLE_MAIL}.

Viele Grüße
Deine JDAV {SEKTION}""".format(SEKTION=SEKTION, RESPONSIBLE_MAIL=RESPONSIBLE_MAIL),
)


ADDRESS = get_text(
    "address",
    default="""JDAV {SEKTION}
{STREET}
{PLACE}""".format(SEKTION=SEKTION, STREET=SEKTION_STREET, PLACE=SEKTION_TOWN),
)


NOTIFY_EXCURSION_PARTICIPANT_LIST = get_text(
    "notify_excursion_participant_list",
    default="""Hallo {name},

deine Ausfahrt {excursion} steht kurz bevor. Damit die Sektion dich im Notfall gut unterstützen kann, benötigt
die Geschäftsstelle eine aktuelle Kriseninterventionsliste, das heißt eine Teilnehmendenliste der Ausfahrt.

Das Verschicken der Liste passiert automatisch zum Zeitpunkt: {sending_time}.

Das sind die aktuell in der Ausfahrt eingetragenen Teilnehmenden:
{participants}

Falls diese Liste nicht mehr aktuell ist, gehe bitte umgehend auf {excursion_link} und trage die Daten nach.

Viele Grüße
Dein KOMPASS""",
)

SEND_EXCURSION_CRISIS_LIST = get_text(
    "send_excursion_crisis_list",
    default="""Hallo zusammen,

vom {excursion_start} bis {excursion_end} findet die Ausfahrt {excursion} der Jugend statt. Die
Ausfahrt wird geleitet von {leaders}.

Im Anhang findet ihr die Kriseninterventionsliste.

Viele Grüße
Euer KOMPASS""",
)

SEND_STATEMENT_SUMMARY = get_text(
    "send_statement_summary",
    default="""Hallo zusammen,

anbei findet ihr die Abrechnung inklusive Belege für {statement}. Die Überweisungen
wurden wie beschrieben ausgeführt.

Viele Grüße
Euer KOMPASS""",
)


MATERIAL_RESERVATION_CONFIRMED_TEXT = get_text(
    "material_reservation_confirmed",
    default="""Hallo {name},

für dich ist vom {start} bis zum {end} folgendes Material reserviert:

{parts}

Deine Reservierungen und dein Material findest du hier:

{link}

Viele Grüße
Dein KOMPASS""",
)

MATERIAL_REQUEST_TEXT = get_text(
    "material_request",
    default="""Hallo {name},

{borrower} fragt vom {start} bis zum {end} folgendes Material der Gruppe {group} an:

{parts}

Bitte gib die Anfrage frei oder lehne sie ab:

{link}

Ohne Antwort bis zum Beginn wird die Anfrage automatisch abgelehnt.

Viele Grüße
Dein KOMPASS""",
)

MATERIAL_REQUEST_RECEIVED_TEXT = get_text(
    "material_request_received",
    default="""Hallo {name},

du hast vom {start} bis zum {end} folgendes Material angefragt:

{parts}

Ein Teil davon gehört {groups}. Sobald dort entschieden ist, bekommst du Bescheid.

Viele Grüße
Dein KOMPASS""",
)

MATERIAL_REQUEST_APPROVED_TEXT = get_text(
    "material_request_approved",
    default="""Hallo {name},

deine Materialanfrage vom {start} bis zum {end} wurde freigegeben:

{parts}

Kommentar: {comment}

Deine Reservierungen findest du hier:

{link}

Viele Grüße
Dein KOMPASS""",
)

MATERIAL_REQUEST_DECLINED_TEXT = get_text(
    "material_request_declined",
    default="""Hallo {name},

deine Materialanfrage vom {start} bis zum {end} wurde leider abgelehnt:

{parts}

Kommentar: {comment}

Vielleicht findest du anderes Material hier:

{link}

Viele Grüße
Dein KOMPASS""",
)

MATERIAL_HOLDER_NOTICE_TEXT = get_text(
    "material_holder_notice",
    default="""Hallo {name},

{borrower} hat ab dem {start} Material reserviert, das gerade bei dir ist:

{parts}

Bitte bring es rechtzeitig zurück oder gib es direkt weiter. Dein Material findest du hier:

{link}

Viele Grüße
Dein KOMPASS""",
)

MATERIAL_PICKUP_REMINDER_TEXT = get_text(
    "material_pickup_reminder",
    default="""Hallo {name},

morgen beginnt deine Materialreservierung bis zum {end}:

{parts}

Beim Abholen trägst du die Teile hier aus:

{link}

Viele Grüße
Dein KOMPASS""",
)

MATERIAL_RETURN_REMINDER_TEXT = get_text(
    "material_return_reminder",
    default="""Hallo {name},

folgendes Material ist am {due} zurückzugeben:

{parts}

Bitte bring es zurück und trage die Rückgabe hier ein:

{link}

Viele Grüße
Dein KOMPASS""",
)

MATERIAL_INSPECTION_REMINDER_TEXT = get_text(
    "material_inspection_reminder",
    default="""Hallo {name},

bei folgendem PSA-Material, das gerade bei dir ist, steht bald die Prüfung an
oder ist schon überfällig:

{parts}

Bitte gib es rechtzeitig vor dem Termin beim Materialteam zur Prüfung ab.
Ansprechpersonen:

{contacts}

Erreichen kannst du das Materialteam über den Materialbereich:

{material}

Abgeben kannst du es auch hier:

{locations}

Dein Material findest du hier:

{link}

Viele Grüße
Dein KOMPASS""",
)

MATERIAL_PIECE_RETIRED_TEXT = get_text(
    "material_piece_retired",
    default="""Hallo {name},

{part} aus deiner Reservierung vom {start} bis zum {end} wurde aus dem Bestand
genommen, und kein anderes Teil ist in diesem Zeitraum frei. Deine Reservierung umfasst jetzt noch:

{parts}

Ist nichts mehr übrig, ist die Reservierung storniert. Vielleicht findest du
anderes Material hier:

{link}

Viele Grüße
Dein KOMPASS""",
)

FEEDBACK_RESPONSE_TEXT = get_text(
    "feedback_response",
    default="""Hallo {name},

vielen Dank für dein Feedback! {responder} hat dir geantwortet:

{response}
{status}
Du hattest geschrieben:

{message}

Viele Grüße
Dein KOMPASS""",
)

DAV_CONFIRMATION_DIGEST_TEXT = get_text(
    "dav_confirmation_digest",
    default="""Hallo,

im Kompass der JDAV {SEKTION} wurden DAV-Mitgliedsnummern angegeben ({{count}}).
Bitte prüft bei jeder, ob das eine Mitgliedschaft in unserer Sektion ist, und bestätigt
sie dann über ihren Link:

{{members}}

Die Links sind {{days}} Tage gültig.

Viele Grüße
Dein KOMPASS""".format(SEKTION=SEKTION),
)

STATEMENT_REMINDER_TEXT = get_text(
    "statement_reminder",
    default="""Hallo {name},

deine Ausfahrt {excursion} ({time_period}) ist seit dem {end} vorbei. {status}

Bitte lege die Abrechnung an bzw. vervollständige sie und reiche sie ein:

{link}

Ohne eingereichte Abrechnung kann die Sektion weder Auslagen erstatten noch Zuschüsse
auszahlen. Falls ihr bereits anders abgerechnet habt, melde dich bitte bei {finance_mail}.

Viele Grüße
Dein KOMPASS""",
)
