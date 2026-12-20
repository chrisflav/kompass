import { Fragment, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { ApiError, client, unwrap } from "../../api/http";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { allows, useHiddenFields, usePermissions } from "../../api/me";
import { useSectionHelp } from "../../api/helpTexts";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import {
  Badge,
  Button,
  DataTable,
  EditableDetail,
  Menu,
  Modal,
  PageHeader,
  QueryBoundary,
  Select,
  Tabs,
  useConfirmDialog,
  useToast,
  type Crumb,
  type DetailRow,
  formatDate,
  boolBadge,
} from "../../components/ui";
import type { components } from "../../api/schema";

type RegistrationBrief = components["schemas"]["RegistrationBrief"];
type MemberOut = components["schemas"]["MemberOut"];

/* --- list ----------------------------------------------------------------
 * Full parity with MemberUnconfirmedAdmin: all list_display columns (name,
 * birth date, age, group, email confirmed, alternative email confirmed,
 * registration form), search over prename/lastname/email, filters (group,
 * email confirmed, alternative email confirmed, registration form). */

export function RegistrationsList() {
  const navigate = useNavigate();
  const hidden = useHiddenFields();
  const birthShown = hidden.shown("member", "birth_date");
  const mailShown = hidden.shown("member", "confirmed_mail");
  // Whether the alternative address is confirmed says nothing without it.
  const altMailShown =
    hidden.shown("member", "alternative_email") &&
    hidden.shown("member", "confirmed_alternative_mail");
  const formShown = hidden.shown("member", "registration_form");
  const query = useApiQuery(["registrations"], () =>
    unwrap(client.GET("/api/members/registrations")),
  );
  const rows = query.data ?? [];

  const groupOptions = useMemo(() => {
    const names = new Set<string>();
    rows.forEach((r) => r.groups.forEach((g) => names.add(g)));
    return [...names].sort().map((g) => ({ value: g, label: g }));
  }, [rows]);

  const config: ListViewConfig<RegistrationBrief> = useMemo(
    () => ({
      search: (r) => [r.name, r.prename, r.lastname, r.email],
      filters: [
        {
          key: "group",
          label: "Gruppe",
          options: groupOptions,
          match: (r: RegistrationBrief, v: string) => r.groups.includes(v),
        },
        {
          key: "confirmed_mail",
          label: "E-Mail bestätigt",
          options: [
            { value: "yes", label: "Ja" },
            { value: "no", label: "Nein" },
          ],
          match: (r: RegistrationBrief, v: string) => (v === "yes") === Boolean(r.confirmed_mail),
        },
        {
          key: "confirmed_alternative_mail",
          label: "Alt. E-Mail bestätigt",
          options: [
            { value: "yes", label: "Ja" },
            { value: "no", label: "Nein" },
          ],
          match: (r: RegistrationBrief, v: string) =>
            (v === "yes") === Boolean(r.confirmed_alternative_mail),
        },
        {
          key: "registration_form",
          label: "Anmeldeformular",
          options: [
            { value: "yes", label: "Hochgeladen" },
            { value: "no", label: "Fehlt" },
          ],
          match: (r: RegistrationBrief, v: string) =>
            (v === "yes") === Boolean(r.registration_form_uploaded),
        },
      ].filter(
        (f) =>
          ({
            confirmed_mail: mailShown,
            confirmed_alternative_mail: altMailShown,
            registration_form: formShown,
          })[f.key] ?? true,
      ),
      sort: {
        name: (r) => r.lastname,
        birth_date: (r) => r.birth_date,
        age: (r) => r.age,
        confirmed_mail: (r) => r.confirmed_mail,
      },
      defaultSort: { key: "name", dir: "asc" },
    }),
    [groupOptions, mailShown, altMailShown, formShown],
  );

  const view = useListView(rows, config);

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Registrierungen" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
      />
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Keine offenen Registrierungen.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(r) => r.id}
            onRowClick={(r) => navigate(`/kompass/registrations/${r.id}`)}
            sort={view.sort}
            onSort={view.toggleSort}
            columns={[
              { header: "Name", cell: (r) => r.name, sortKey: "name" },
              ...(birthShown
                ? [
                    {
                      header: "Geburtsdatum",
                      cell: (r: RegistrationBrief) => formatDate(r.birth_date),
                      sortKey: "birth_date",
                    },
                    {
                      header: "Alter",
                      cell: (r: RegistrationBrief) => r.age ?? "—",
                      sortKey: "age",
                    },
                  ]
                : []),
              { header: "Gruppen", cell: (r) => r.groups.join(", ") || "—" },
              ...(mailShown
                ? [
                    {
                      header: "E-Mail bestätigt",
                      cell: (r: RegistrationBrief) =>
                        r.confirmed_mail ? <Badge tone="success">Ja</Badge> : "—",
                      sortKey: "confirmed_mail",
                    },
                  ]
                : []),
              ...(altMailShown
                ? [
                    {
                      header: "Alt. E-Mail bestätigt",
                      cell: (r: RegistrationBrief) =>
                        r.alternative_email ? boolBadge(r.confirmed_alternative_mail) : "—",
                    },
                  ]
                : []),
              ...hidden.when("member", "registration_form", {
                header: "Anmeldeformular",
                cell: (r: RegistrationBrief) =>
                  r.registration_form_uploaded ? <Badge tone="success">Ja</Badge> : "—",
              }),
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- detail + registration actions --------------------------------------- */

export function RegistrationDetailPage() {
  const { id } = useParams();
  const memberId = Number(id);
  // Registrations are unconfirmed members, which the default /{member_id} route
  // (Member.objects, confirmed-only) 404s on — use the registrations detail route.
  const query = useApiQuery(["registrations", memberId], () =>
    unwrap(
      client.GET("/api/members/registrations/{registration_id}", {
        params: { path: { registration_id: memberId } },
      }),
    ),
  );
  const crumbs: Crumb[] = [
    { label: "Registrierungen", to: "/kompass/registrations" },
    { label: query.data?.name ?? "Registrierung" },
  ];

  return (
    <QueryBoundary query={query}>
      {(member: MemberOut) => <RegistrationDetailBody member={member} crumbs={crumbs} />}
    </QueryBoundary>
  );
}

/** The subset of fields ``MemberUnconfirmedAdmin``'s change form exposes. */
function makeRegistrationForm(m: MemberOut) {
  return {
    prename: m.prename ?? "",
    lastname: m.lastname ?? "",
    email: m.email ?? "",
    alternative_email: m.alternative_email ?? "",
    phone_number: m.phone_number ?? "",
    birth_date: m.birth_date ?? "",
    gender: String(m.gender ?? ""),
    comments: m.comments ?? "",
    legal_guardians: m.legal_guardians ?? "",
    street: m.street ?? "",
    plz: m.plz ?? "",
    town: m.town ?? "",
    address_extra: m.address_extra ?? "",
    allergies: m.allergies ?? "",
    medication: m.medication ?? "",
    photos_may_be_taken: Boolean(m.photos_may_be_taken),
  };
}

function fileRow(label: string, field: string, url: string | null | undefined): DetailRow {
  return {
    label,
    field,
    value: url ? (
      <a href={url} target="_blank" rel="noreferrer">
        Öffnen
      </a>
    ) : (
      "—"
    ),
  };
}

/* Grouped display of the MemberUnconfirmed change-view fieldsets, editable in
 * place (the admin's change form) plus the registration workflow actions. */
function RegistrationDetailBody({ member, crumbs }: { member: MemberOut; crumbs: Crumb[] }) {
  const toast = useToast();
  const { can } = usePermissions();
  const hidden = useHiddenFields();
  const [editing, setEditing] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const [form, setForm] = useState(() => makeRegistrationForm(member));
  const enumsQuery = useApiQuery(
    ["members", "enums"],
    () => unwrap(client.GET("/api/members/enums")),
    { enabled: editing },
  );
  const genderChoices = enumsQuery.data?.gender ?? [];

  const save = useApiMutation(
    () =>
      unwrap(
        client.PATCH("/api/members/registrations/{registration_id}", {
          params: { path: { registration_id: member.id } },
          body: hidden.omit(
            {
              ...form,
              gender: form.gender === "" ? undefined : Number(form.gender),
              birth_date: form.birth_date || null,
            },
            "member",
          ),
        }),
      ),
    {
      invalidate: [["registrations"], ["registrations", member.id]],
      onSuccess: () => {
        toast.success("Gespeichert.");
        setEditing(false);
      },
      onError: (e: Error) => {
        if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
        toast.error(e.message);
      },
    },
  );

  // Every text/area field of the form is seeded as a string by
  // makeRegistrationForm, so form[key] is never null/undefined here.
  const text = (key: keyof typeof form, type = "text") => (
    <input
      type={type}
      value={String(form[key])}
      onChange={(e) => setForm({ ...form, [key]: e.target.value })}
    />
  );
  const area = (key: keyof typeof form) => (
    <textarea
      value={String(form[key])}
      onChange={(e) => setForm({ ...form, [key]: e.target.value })}
    />
  );
  const check = (key: keyof typeof form) => (
    <input
      type="checkbox"
      checked={Boolean(form[key])}
      onChange={(e) => setForm({ ...form, [key]: e.target.checked })}
    />
  );

  const mainRows: DetailRow[] = [
    { label: "Name", value: member.name },
    { label: "Vorname", field: "prename", value: member.prename, edit: text("prename") },
    { label: "Nachname", field: "lastname", value: member.lastname, edit: text("lastname") },
    { label: "E-Mail", field: "email", value: member.email || "—", edit: text("email", "email") },
    { label: "E-Mail bestätigt", field: "confirmed_mail", value: boolBadge(member.confirmed_mail) },
    {
      label: "Alternative E-Mail",
      field: "alternative_email",
      value: member.alternative_email || "—",
      edit: text("alternative_email", "email"),
    },
    {
      label: "Alternative E-Mail bestätigt",
      field: "confirmed_alternative_mail",
      value: boolBadge(member.confirmed_alternative_mail),
    },
    {
      label: "Telefon",
      field: "phone_number",
      value: member.phone_number || "—",
      edit: text("phone_number"),
    },
    {
      label: "Geburtsdatum",
      field: "birth_date",
      value: formatDate(member.birth_date),
      edit: text("birth_date", "date"),
    },
    ...hidden.when<DetailRow>("member", "birth_date", { label: "Alter", value: member.age ?? "—" }),
    {
      label: "Geschlecht",
      field: "gender",
      value: member.gender_display || member.gender_str,
      edit: (
        <Select
          value={String(form.gender)}
          onChange={(v) => setForm({ ...form, gender: v })}
          options={genderChoices.map((c) => ({ value: String(c.value), label: c.label }))}
        />
      ),
    },
    {
      label: "Gruppen",
      value: member.groups.length ? member.groups.map((g) => g.name).join(", ") : "—",
    },
    fileRow("Anmeldeformular", "registration_form", member.registration_form),
    fileRow("Bild", "image", member.image),
    { label: "Eintrittsdatum", field: "join_date", value: formatDate(member.join_date) },
    { label: "Austrittsdatum", field: "leave_date", value: formatDate(member.leave_date) },
    {
      label: "Kommentare",
      field: "comments",
      value: member.comments || "—",
      edit: area("comments"),
    },
    {
      label: "Erziehungsberechtigte",
      field: "legal_guardians",
      value: member.legal_guardians || "—",
      edit: area("legal_guardians"),
    },
    { label: "DAV-Ausweisnummer", field: "dav_badge_no", value: member.dav_badge_no || "—" },
    { label: "Echo erhalten", field: "echoed", value: boolBadge(member.echoed) },
    // Hidden without the field permission, as in the admin (the API sends null).
    ...(can("members.may_set_auth_user")
      ? [{ label: "Nutzer*in", field: "user", value: member.user_display || "—" }]
      : []),
    { label: "Bestätigt", field: "confirmed", value: boolBadge(member.confirmed) },
    { label: "Erstellt", field: "created", value: formatDate(member.created) },
  ];

  const contactRows: DetailRow[] = [
    {
      label: "Straße und Hausnummer",
      field: "street",
      value: member.street || "—",
      edit: text("street"),
    },
    { label: "PLZ", field: "plz", value: member.plz || "—", edit: text("plz") },
    { label: "Ort", field: "town", value: member.town || "—", edit: text("town") },
    {
      label: "Adresszusatz",
      field: "address_extra",
      value: member.address_extra || "—",
      edit: text("address_extra"),
    },
    { label: "Land", field: "country", value: member.country || "—" },
    { label: "IBAN", field: "iban", value: member.iban || "—" },
  ];

  const skillsRows: DetailRow[] = [
    { label: "Schwimmabzeichen", field: "swimming_badge", value: boolBadge(member.swimming_badge) },
    { label: "Kletterabzeichen", field: "climbing_badge", value: member.climbing_badge || "—" },
    {
      label: "Alpine Erfahrung",
      field: "alpine_experience",
      value: member.alpine_experience || "—",
    },
  ];

  const othersRows: DetailRow[] = [
    {
      label: "Allergien",
      field: "allergies",
      value: member.allergies || "—",
      edit: area("allergies"),
    },
    {
      label: "Tetanusimpfung",
      field: "tetanus_vaccination",
      value: member.tetanus_vaccination || "—",
    },
    {
      label: "Medikamente",
      field: "medication",
      value: member.medication || "—",
      edit: area("medication"),
    },
    {
      label: "Fotos dürfen gemacht werden",
      field: "photos_may_be_taken",
      value: boolBadge(member.photos_may_be_taken),
      edit: check("photos_may_be_taken"),
    },
  ];

  const orgRows: DetailRow[] = [
    {
      label: "Führungszeugnis vorgelegt am",
      field: "good_conduct_certificate_presented_date",
      value: formatDate(member.good_conduct_certificate_presented_date),
    },
    ...hidden.when<DetailRow>("member", "good_conduct_certificate_presented_date", {
      label: "Führungszeugnis gültig",
      value: boolBadge(member.good_conduct_certificate_valid),
    }),
    { label: "Schlüssel", field: "has_key", value: boolBadge(member.has_key) },
    {
      label: "Freikarte Halle",
      field: "has_free_ticket_gym",
      value: boolBadge(member.has_free_ticket_gym),
    },
  ];

  const panel = (rows: DetailRow[]) => (
    <EditableDetail rows={hidden.rows(rows, "member")} editing={editing} errors={fieldErrors} />
  );
  // A tab whose every field is hidden is left out.
  const tab = (id: string, label: string, rows: DetailRow[]) =>
    hidden.rows(rows, "member").length ? [{ id, label, content: panel(rows) }] : [];

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        save.mutate(undefined);
      }}
    >
      <PageHeader
        breadcrumbs={crumbs}
        actions={
          editing ? (
            <Fragment key="edit">
              <Button type="button" variant="ghost" onClick={() => setEditing(false)}>
                Abbrechen
              </Button>
              <Button type="submit" busy={save.isPending}>
                Speichern
              </Button>
            </Fragment>
          ) : (
            <Fragment key="view">
              <Button type="button" variant="ghost" onClick={() => history.back()}>
                Zurück
              </Button>
              <RegistrationActions member={member} />
              <ForceConfirmAction member={member} />
              {allows(member, "change") && (
                <Button
                  type="button"
                  onClick={() => {
                    setForm(makeRegistrationForm(member));
                    setFieldErrors({});
                    setEditing(true);
                  }}
                >
                  Bearbeiten
                </Button>
              )}
            </Fragment>
          )
        }
      />
      <Tabs
        tabs={[
          { id: "stammdaten", label: "Stammdaten", content: panel(mainRows) },
          ...tab("kontakt", "Kontaktdaten", contactRows),
          ...tab("skills", "Fähigkeiten", skillsRows),
          ...tab("sonstiges", "Sonstiges", othersRows),
          ...(can("members.may_change_organizationals")
            ? tab("org", "Organisatorisch", orgRows)
            : []),
          {
            id: "notfall",
            label: "Notfallkontakte",
            content: <RegistrationEmergencyContacts registrationId={member.id} />,
          },
        ]}
      />
    </form>
  );
}

/** Read-only emergency contacts for an unconfirmed registration (admin
 * `EmergencyContactInline` on `MemberUnconfirmedAdmin`). */
function RegistrationEmergencyContacts({ registrationId }: { registrationId: number }) {
  const sectionHelp = useSectionHelp();
  const query = useApiQuery(["registrations", registrationId, "emergency-contacts"], () =>
    unwrap(
      client.GET("/api/members/registrations/{registration_id}/emergency-contacts", {
        params: { path: { registration_id: registrationId } },
      }),
    ),
  );
  const note = sectionHelp("emergency-contacts");
  return (
    <div>
      {note && <p className="fieldset-help">{note}</p>}
      <QueryBoundary query={query} empty="Keine Notfallkontakte hinterlegt.">
        {(rows: components["schemas"]["MemberEmergencyContactOut"][]) => (
          <DataTable
            rows={rows}
            rowKey={(c) => c.id}
            columns={[
              { header: "Vorname", cell: (c) => c.prename || "—" },
              { header: "Nachname", cell: (c) => c.lastname || "—" },
              { header: "E-Mail", cell: (c) => c.email || "—" },
              { header: "Telefon", cell: (c) => c.phone_number || "—" },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/** Confirm a registration whose alternative email cannot be confirmed (issue
 * #286): behind an explicit acknowledgement, the API marks the alternative
 * address confirmed and confirms the registration. Only offered while that
 * address is set and unconfirmed — otherwise the plain confirmation applies —
 * and once the primary address is confirmed, which the API still requires. */
function ForceConfirmAction({ member }: { member: MemberOut }) {
  const toast = useToast();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [acknowledged, setAcknowledged] = useState(false);

  function close() {
    setOpen(false);
    setAcknowledged(false);
  }

  const mutation = useApiMutation<MemberOut, void>(
    () =>
      unwrap(
        client.POST("/api/members/{member_id}/force-confirm", {
          params: { path: { member_id: member.id } },
          body: { acknowledge: true },
        }),
      ),
    {
      invalidate: [["members"], ["registrations"], ["members", member.id]],
      // Like the plain confirmation: the record is now a full member.
      onSuccess: () => {
        toast.success("Registrierung bestätigt.");
        navigate(`/kompass/members/${member.id}`);
      },
      onError: (e: Error) => {
        close();
        toast.error(e.message);
      },
    },
  );

  if (
    !allows(member, "confirm") ||
    !member.confirmed_mail ||
    !member.alternative_email ||
    member.confirmed_alternative_mail
  )
    return null;

  return (
    <>
      <Button type="button" variant="ghost" onClick={() => setOpen(true)}>
        Bestätigung erzwingen
      </Button>
      {open && (
        <Modal title="Bestätigung erzwingen" onClose={close} size="sm">
          <div className="stack">
            <p>
              Die alternative E-Mail-Adresse von {member.name} ({member.alternative_email}) wurde
              nicht bestätigt.
            </p>
            <p>
              Du kannst die fehlende Bestätigung manuell übergehen. Die Registrierung wird
              bestätigt und die alternative E-Mail-Adresse als bestätigt markiert. Die primäre
              E-Mail-Adresse muss weiterhin bestätigt sein.
            </p>
            <label className="inline-check">
              <input
                type="checkbox"
                checked={acknowledged}
                onChange={(e) => setAcknowledged(e.target.checked)}
              />
              Ich bestätige, dass ich die fehlende Bestätigung der alternativen E-Mail-Adresse
              manuell übergehen möchte.
            </label>
            <div className="row-actions">
              <Button
                type="button"
                busy={mutation.isPending}
                disabled={!acknowledged}
                onClick={() => mutation.mutate()}
              >
                Bestätigung erzwingen
              </Button>
              <Button type="button" variant="ghost" onClick={close}>
                Abbrechen
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}

/** Registration workflow actions (mirrors the MemberUnconfirmed admin). */
function RegistrationActions({ member }: { member: MemberOut }) {
  const toast = useToast();
  const navigate = useNavigate();
  const confirm = useConfirmDialog();

  const confirmMutation = useApiMutation<MemberOut, void>(
    () =>
      unwrap(
        client.POST("/api/members/{member_id}/confirm", {
          params: { path: { member_id: member.id } },
        }),
      ),
    {
      invalidate: [["members"], ["registrations"], ["members", member.id]],
      // Once confirmed the record is a full member and no longer resolvable as a
      // registration, so move to its new home rather than leaving a dead page.
      onSuccess: () => {
        toast.success("Registrierung bestätigt.");
        navigate(`/kompass/members/${member.id}`);
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const mailConfirmMutation = useApiMutation<MemberOut, boolean>(
    (rerequest: boolean) =>
      unwrap(
        client.POST("/api/members/{member_id}/request-mail-confirmation", {
          params: { path: { member_id: member.id }, query: { rerequest } },
        }),
      ),
    {
      invalidate: [["members"], ["registrations"], ["members", member.id]],
      onSuccess: () => toast.success("E-Mail-Bestätigung angefordert."),
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const registrationFormMutation = useApiMutation<MemberOut, void>(
    () =>
      unwrap(
        client.POST("/api/members/{member_id}/request-registration-form", {
          params: { path: { member_id: member.id } },
        }),
      ),
    {
      invalidate: [["members"], ["registrations"], ["members", member.id]],
      onSuccess: () => toast.success("Anfrage für den Anmeldebogen verschickt."),
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const demoteMutation = useApiMutation<undefined, void>(
    () =>
      unwrap(
        client.POST("/api/members/{member_id}/demote-to-waiter", {
          params: { path: { member_id: member.id } },
        }),
      ),
    {
      invalidate: [["members"], ["registrations"], ["members", member.id], ["waiters"]],
      // Now a waiting-list entry, not a registration — land on the waiting list.
      onSuccess: () => {
        toast.success("Auf die Warteliste zurückgestuft.");
        navigate("/kompass/waiters");
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const busy =
    confirmMutation.isPending ||
    mailConfirmMutation.isPending ||
    registrationFormMutation.isPending ||
    demoteMutation.isPending;

  // Offered as the registration's `permissions` allow them.
  const offered = (["confirm", "request_registration_form", "demote_to_waiter"] as const).some(
    (flag) => allows(member, flag),
  );
  if (!offered) return null;
  return (
    <Menu label="Aktionen">
      {allows(member, "confirm") && (
        <Button
          type="button"
          variant="ghost"
          busy={busy}
          onClick={async () => {
            if (
              await confirm({
                title: "Registrierung bestätigen",
                message: `${member.name} als Mitglied bestätigen?`,
                confirmLabel: "Bestätigen",
              })
            )
              confirmMutation.mutate();
          }}
        >
          Bestätigen
        </Button>
      )}
      {allows(member, "change") && (
        <>
          <Button
            type="button"
            variant="ghost"
            busy={busy}
            onClick={() => mailConfirmMutation.mutate(true)}
          >
            Bestätigungsmail an alle Adressen senden
          </Button>
          <Button
            type="button"
            variant="ghost"
            busy={busy}
            onClick={() => mailConfirmMutation.mutate(false)}
          >
            Bestätigungsmail nur an offene Adressen
          </Button>
        </>
      )}
      {allows(member, "request_registration_form") && (
        <Button
          type="button"
          variant="ghost"
          busy={busy}
          onClick={async () => {
            if (
              await confirm({
                title: "Anmeldebogen anfordern",
                message: `${member.name} per E-Mail auffordern, den unterschriebenen Anmeldebogen hochzuladen?`,
                confirmLabel: "Senden",
              })
            )
              registrationFormMutation.mutate();
          }}
        >
          Anmeldebogen anfordern
        </Button>
      )}
      {allows(member, "demote_to_waiter") && (
        <Button
          type="button"
          variant="danger"
          busy={busy}
          onClick={async () => {
            if (
              await confirm({
                title: "Auf Warteliste zurückstufen",
                message: `${member.name} auf die Warteliste zurückstufen?`,
                confirmLabel: "Zurückstufen",
                danger: true,
              })
            )
              demoteMutation.mutate();
          }}
        >
          Auf Warteliste zurückstufen
        </Button>
      )}
    </Menu>
  );
}
