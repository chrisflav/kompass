.. _user_manual/protokoll:

Protokoll und Verlauf
=====================

Der Kompass protokolliert, wer was wann getan hat: jede Änderung an Daten (mit den geänderten
Feldern, alten und neuen Werten), jedes Lesen über den Kompass (wer welche Mitglieder,
Ausfahrten, Abrechnungen usw. angesehen hat), jedes Herunterladen von Dokumenten und Exporten,
jedes Öffnen hochgeladener Dateien (Anmeldeformulare, Belege, Nachweise, Anhänge) und Ereignisse
wie "Echo angefordert", An- und Abmeldungen, fehlgeschlagene Anmeldungen, Einladungen,
eingereichte und abgewickelte Abrechnungen oder verschickte Nachrichten. Zu jedem Eintrag
gehören Zeitpunkt, Person, Zugang (Browser, Zugangstoken oder Anwendung) und IP-Adresse.

Passwörter, Schlüssel, Tokens und IBANs stehen nie im Protokoll, nur dass sie geändert wurden.
Lese-Einträge werden nach 90 Tagen gelöscht, alle anderen nach einem Jahr (die Sektion kann
andere Fristen einstellen).

Verlauf
-------

Auf der Seite eines Mitglieds, einer Ausfahrt, einer Abrechnung und einer Nachricht zeigt der
Reiter "Verlauf", wie sich das Objekt verändert hat: wer es wann angelegt und geändert hat, mit
den geänderten Feldern, und welche Ereignisse es betrafen. Den Verlauf sieht, wer das Objekt
bearbeiten darf. Wer es nur gelesen hat und von welcher IP-Adresse aus geändert wurde, steht dort
nicht.

Protokoll
---------

Die Seite "Protokoll" zeigt das ganze Protokoll, mit Filtern nach Art, Aktion, Objekt, Person,
Zeitraum und Anfrage (alle Einträge einer einzelnen Anfrage). Sie ist nur für Prüfende sichtbar:
Superuser und Konten mit der Berechtigung "Can view Audit entry" (``audit.view_auditentry``),
die keine der vorgegebenen Gruppen hat. Niemand kann Einträge ändern oder löschen.
