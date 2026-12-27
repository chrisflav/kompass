.. _user_manual/protokoll:

Protokoll und Verlauf
=====================

Der Kompass protokolliert, wer was wann getan hat: jede Änderung an Daten (welche Felder
geändert wurden, aber nie deren alte oder neue Werte), jedes Lesen über den Kompass (wer welche Mitglieder,
Ausfahrten, Abrechnungen usw. angesehen hat), jedes Herunterladen von Dokumenten und Exporten,
jedes Öffnen hochgeladener Dateien (Anmeldeformulare, Belege, Nachweise, Anhänge) und Ereignisse
wie "Echo angefordert", An- und Abmeldungen, fehlgeschlagene Anmeldungen, Einladungen,
eingereichte und abgewickelte Abrechnungen oder verschickte Nachrichten. Zu jedem Eintrag
gehören Zeitpunkt, Person, Zugang (Browser, Zugangstoken oder Anwendung) und IP-Adresse.

Werte stehen nie im Protokoll, also auch keine Passwörter, Gesundheitsdaten oder Adressen: nur,
wer welche Felder welches Datensatzes wann geändert hat. Schlüssel in Links (Echo, Bestätigung)
werden unkenntlich gemacht. Verweigerte Zugriffe auf einzelne Datensätze werden als
"Zugriff verweigert" festgehalten.
Lese-Einträge werden nach 90 Tagen gelöscht, alle anderen nach einem Jahr (die Sektion kann
andere Fristen einstellen).

Verlauf
-------

Auf der Seite eines Mitglieds, einer Ausfahrt, einer Abrechnung und einer Nachricht zeigt der
Reiter "Verlauf", wie sich das Objekt verändert hat: wer es wann angelegt und welche Felder
geändert hat, und welche Ereignisse es betrafen. Den Verlauf sieht, wer das Objekt bearbeiten darf.
Wer es nur gelesen hat und von welcher IP-Adresse oder Anfrage aus geändert wurde, steht dort
nicht, und auch nicht die Namen von Feldern, die man auf der Seite des Objekts nicht sehen darf
(etwa "Hat Jugendraumschlüssel" ohne die Berechtigung für organisatorische Felder).

Protokoll
---------

Die Seite *Verwaltung* > `Protokoll`_ zeigt das ganze Protokoll, mit Filtern nach Art, Aktion,
Objekt, Person, Zeitraum und Anfrage (alle Einträge einer einzelnen Anfrage). Sie ist nur für
Prüfende sichtbar: Superuser und Konten mit der Berechtigung ``audit.view_auditentry``. Keine der
vorgegebenen Rechtegruppen enthält diese Berechtigung: man nimmt sie unter *Verwaltung* >
*Rechtegruppen* in eine eigene Rechtegruppe auf und ordnet dieser unter *Verwaltung* >
*Benutzer\*innen* die Konten der Prüfenden zu. Niemand kann Einträge ändern oder löschen.

.. _Protokoll: /kompass/protokoll
