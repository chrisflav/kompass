.. _user_manual/myprofile:

Mein Profil
===========

Der Kompass verwaltet vor allem die aktiven Personen in einer Sektion, jeder und jede hat ein persönliches Profil im Kompass.
Auch Du tauchst in der Teilnehmer\*innenübersicht auf. Du kannst dein Profil am einfachsten erreichen, indem
du oben rechts auf deinen Namen klickst und im Menü "Mein Profil" auswählst.

Aufbau des Profils
------------------

Dein Profil ist genauso aufgebaut wie das Profil jeder anderen Person im Kompass. Es enthält verschiedene Reiter mit unterschiedlichen Informationen.
Der Aufbau des Profils ist im Detail in :ref:`detailansicht` beschrieben.

Mein Profil bearbeiten
----------------------
Du kannst über die allgemeinen Informationen der Teilnehmer\*in-Detailansicht hinaus in deinem eigenen Profil noch weitere Informationen pflegen:

- Im Reiter "Kontaktdaten" kannst du neben deiner Anschrift auch deine IBAN/Kontonummer eintragen. Diese wird z.B. benötigt, wenn du :ref:`abrechnung_einreichen` und ausgelegtes Geld erstattet bekommen möchtest.
- Im Reiter "Ausbildungen" kannst du deine besuchten Aus- und Fortbildungen eintragen. Mehr dazu findest du unter :ref:`user_manual/training`.
- Im Reiter "Notfallkontakte" kannst du Personen hinterlegen, die im Notfall kontaktiert werden sollen.

Diese und allen weiteren Informationen in deinem Profil solltest du immer aktuell halten.

Kein Zugang zu Kompass
----------------------
Anmelden dürfen sich im Kompass nur Konten mit *Kompass-Zugang*. Hat dein Konto keinen, zeigt
Kompass nach der Anmeldung „Kein Zugang zu Kompass“ und meldet dich wieder ab. Wende dich dann an
die Administration deiner Sektion: sie kann den Kompass-Zugang unter *Verwaltung* >
*Benutzer\*innen* vergeben.

.. _user_manual/two_factor:

Zwei-Faktor-Authentifizierung
-----------------------------

Mit einem zweiten Faktor ist dein Konto auch dann geschützt, wenn jemand dein Passwort kennt:
Nach dem Passwort fragt Kompass zusätzlich nach einem Code aus einer Authenticator-App oder nach
einem Sicherheitsschlüssel. Die Einstellungen findest du im Menü unter deinem Namen bei
"Zwei-Faktor-Authentifizierung". Ob du sie nutzt, entscheidest du selbst, außer sie ist für
dein Konto vorgeschrieben (siehe unten).

Bevor die Seite deine Faktoren zeigt, bestätigst du, dass du es bist: solange du noch keinen
zweiten Faktor hast, mit deinem Passwort, danach mit einem deiner Faktoren (Code aus der App,
Sicherheitsschlüssel oder Wiederherstellungscode), die Standardmethode zuerst. Die Bestätigung gilt zehn Minuten, dann fragt
die Seite erneut.

Über "Faktor hinzufügen" wählst du, was du einrichten willst:

- **Authenticator-App** (z.B. Aegis, Google Authenticator, Microsoft Authenticator, 2FAS): Gib
  der App einen Namen, scanne den QR-Code mit der App (oder tippe den angezeigten Schlüssel ab)
  und gib zur Bestätigung den Code ein, den die App anzeigt.
- **Sicherheitsschlüssel oder Passkey** (z.B. ein YubiKey, dein Smartphone oder der
  Fingerabdrucksensor deines Laptops): Gib einen Namen ein und folge dann den Anweisungen deines
  Browsers. Kann der Schlüssel dich selbst prüfen (per PIN oder Fingerabdruck), wird er als
  **Passkey** eingerichtet und angezeigt. Mit einem Passkey kannst du dich auf der Anmeldeseite
  über "Mit Passkey anmelden" auch ganz ohne Benutzername und Passwort anmelden. Ein Schlüssel
  ohne diese Prüfung dient nur als zweiter Faktor nach dem Passwort; Kompass sagt dir das beim
  Hinzufügen.

Du kannst mehrere Apps und Schlüssel einrichten, sie umbenennen und wieder entfernen.

**Standardmethode:** Über "Als Standard festlegen" oder die Auswahl "Bei der Anmeldung zuerst"
legst du fest, was Kompass nach dem Passwort zuerst anbietet: einen bestimmten
Sicherheitsschlüssel, einen beliebigen oder die Authenticator-App. Ein Sicherheitsschlüssel wird
dann gleich abgefragt, für die App steht der Cursor im Codefeld; alle anderen Wege findest du
unter "Andere Methode verwenden". Ohne Festlegung kommt ein Sicherheitsschlüssel vor der App.
Klappt die Abfrage des Schlüssels nicht, fragt Kompass nicht von selbst erneut, sondern bietet
"Erneut versuchen" und die anderen Wege an. Dasselbe gilt für die Bestätigung vor dieser Seite.

**Wiederherstellungscodes:** Wenn du deinen ersten zweiten Faktor einrichtest, zeigt Kompass dir
zehn Wiederherstellungscodes an — nur dieses eine Mal. Bewahre sie sicher auf, etwa ausgedruckt
oder in einem Passwortmanager. Hast du keinen deiner Faktoren zur Hand, meldest du dich nach dem
Passwort mit einem dieser Codes an; jeder Code gilt nur einmal. Unter "Neue Codes erzeugen"
bekommst du jederzeit zehn neue, die alten verlieren dann ihre Gültigkeit.

Hast du alle Faktoren und alle Codes verloren, kann eine Person mit dem Recht, Benutzerkonten zu
bearbeiten, deine Zwei-Faktor-Authentifizierung unter *Verwaltung* > *Benutzer\*innen* zurücksetzen. Danach
genügt wieder dein Passwort, und du kannst neue Faktoren einrichten; ist ein zweiter Faktor für
dich vorgeschrieben, richtest du bei der nächsten Anmeldung gleich einen neuen ein.

**Vorgeschriebene Zwei-Faktor-Authentifizierung:** Deine Sektion kann einen zweiten Faktor für
alle Konten, für die Mitglieder einer Rechtegruppe oder für einzelne Konten vorschreiben. Die
Einstellungsseite zeigt dann an, dass er vorgeschrieben ist und warum: für alle, durch eine
Rechtegruppe oder für dein Konto. Hast du noch keinen zweiten Faktor, fragt Kompass nach deinem
Passwort direkt danach: Du richtest eine Authenticator-App (QR-Code scannen oder Schlüssel
abtippen, dann den Code eingeben) oder einen Sicherheitsschlüssel ein, bekommst deine
Wiederherstellungscodes angezeigt und bist erst danach angemeldet. Brichst du vorher ab, bist du
nicht angemeldet. Warst du schon angemeldet, als die Pflicht dazukam, zeigt Kompass „Für dein
Konto ist die Zwei-Faktor-Authentifizierung vorgeschrieben“: Melde dich ab und wieder an, um den
Faktor einzurichten. Deinen letzten zweiten Faktor kannst du nicht entfernen, solange die Pflicht
besteht; richte vorher einen neuen ein.

Unter *Verwaltung* > *Benutzer\*innen* und *Verwaltung* > *Rechtegruppen* stellt man unter "Zwei-Faktor-Pflicht" ein,
ob ein zweiter Faktor "Vorgeschrieben", "Nicht vorgeschrieben" ist oder die Einstellung
übernommen wird. Die Einstellung eines Kontos geht vor; sonst genügt eine Rechtegruppe, die ihn
vorschreibt, auch wenn eine andere ihn nicht vorschreibt; sonst gilt die Voreinstellung der
Sektion. Wer andere davon ausnehmen will, braucht dieselben Rechte wie zum Zurücksetzen ihrer
Zwei-Faktor-Authentifizierung; das eigene Konto kann nur eine Administrator*in ausnehmen.

Wird ein Faktor hinzugefügt oder entfernt oder deine Zwei-Faktor-Authentifizierung zurückgesetzt,
bekommst du eine E-Mail. Warst du das nicht, melde dich bitte sofort.

.. note::
   Nach fünf Fehlversuchen sperrt Kompass die Anmeldung mit zweitem Faktor für 15 Minuten, bei
   weiteren Fehlversuchen jedes Mal doppelt so lang (höchstens einen Tag). Bei der ersten Sperre
   bekommst du eine E-Mail.

   Meldet sich deine Sektion über einen externen Identitätsanbieter (OIDC) an, verwaltet dieser
   die Zwei-Faktor-Authentifizierung, nicht Kompass.
