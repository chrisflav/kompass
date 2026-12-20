import { Fragment, useMemo, useState, type ReactNode } from "react";
import { Link, Route, useNavigate, useParams, useSearchParams } from "react-router-dom";

import climberIcon from "../../assets/climber.png";
import { allows, useHiddenFields, usePermissions } from "../../api/me";
import { useSite } from "../../api/site";
import { getToken } from "../../auth";
import { API_BASE } from "../../api/client";
import { ApiError, apiFetch, client, downloadArtifact, unwrap } from "../../api/http";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { queryKeys, useGroups, useMembers, useTrainingCategories } from "../../api/queries";
import { useRowHints, useSectionHelp } from "../../api/helpTexts";
import { AuditHistoryTab } from "../audit/AuditHistoryTab";
import { InlineTable } from "../../components/inline";
import { memberSelectionSearch } from "../../components/memberSelection";
import { useFlushRegistry, useInlineDraft, type DraftRow } from "../../components/inlineDraft";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import { MeineGruppen } from "./Meine";
import { RegistrationDetailPage, RegistrationsList } from "./Registrations";
import { TrainingDetailPage, TrainingsList } from "./Trainings";
import { WaiterDetailPage, WaitersList } from "./Waiters";
import { YouthLeaderSearch } from "./YouthLeaderSearch";
import {
  Badge,
  Button,
  DataTable,
  EditableDetail,
  Field,
  Menu,
  Modal,
  MultiSelect,
  PageHeader,
  QueryBoundary,
  Select,
  Tabs,
  type Column,
  type Crumb,
  type DetailRow,
  useConfirmDialog,
  useRowSelection,
  useToast,
  formatDate,
  boolBadge,
} from "../../components/ui";
import type { components } from "../../api/schema";

type MemberBrief = components["schemas"]["MemberBrief"];
type MemberOut = components["schemas"]["MemberOut"];
type MemberCreate = components["schemas"]["MemberCreate"];
type MemberUpdate = components["schemas"]["MemberUpdate"];
type GroupOut = components["schemas"]["GroupOut"];
type AuthUserBrief = components["schemas"]["AuthUserBrief"];
type EnumChoice = components["schemas"]["EnumChoice"];
type EmergencyContactOut = components["schemas"]["MemberEmergencyContactOut"];
type EmergencyContactCreate = components["schemas"]["MemberEmergencyContactCreate"];
type EmergencyContactUpdate = components["schemas"]["MemberEmergencyContactUpdate"];
type MemberDocumentOut = components["schemas"]["MemberInlineDocumentOut"];
type MemberPermissionOut = components["schemas"]["MemberPermissionOut"];
type MemberPermissionIn = components["schemas"]["MemberPermissionIn"];
type TrainingBrief = components["schemas"]["TrainingBrief"];
type TrainingOut = components["schemas"]["TrainingOut"];
type MemberTrainingUpdate = components["schemas"]["MemberTrainingUpdate"];
type SelectionTargetOut = components["schemas"]["SelectionTargetOut"];
type SelectionAddOut = components["schemas"]["SelectionAddOut"];
type SelectionKind = SelectionTargetOut["kind"];

/* Per-member reads, shared by the detail page (which starts them all from the
 * URL id) and the inlines that render them, so both hit the same cache entry. */
const fetchMember = (memberId: number) =>
  unwrap(client.GET("/api/members/{member_id}", { params: { path: { member_id: memberId } } }));
const fetchEmergencyContacts = (memberId: number) =>
  unwrap(
    client.GET("/api/members/{member_id}/emergency-contacts", {
      params: { path: { member_id: memberId } },
    }),
  );
const fetchMemberDocuments = (memberId: number) =>
  unwrap(
    client.GET("/api/members/{member_id}/documents", {
      params: { path: { member_id: memberId } },
    }),
  );
// Only this member's trainings: the list endpoint filters server-side.
const fetchMemberTrainings = (memberId: number) =>
  unwrap(client.GET("/api/members/trainings", { params: { query: { member: memberId } } }));
const fetchPermissionMembers = (memberId: number) =>
  unwrap(
    client.GET("/api/members/{member_id}/permission-members", {
      params: { path: { member_id: memberId } },
    }),
  );

/** Raw activity score → level 1–5, matching the admin's thresholds. */
function activityLevel(score: number): number {
  if (score < 5) return 1;
  if (score < 10) return 2;
  if (score < 20) return 3;
  if (score < 30) return 4;
  return 5;
}

/** Render the activity score as 1–5 climber icons (the old admin's display). */
function activityClimbers(score: number | null | undefined): ReactNode {
  if (score === null || score === undefined) return "—";
  const level = activityLevel(score);
  return (
    <span title={`Aktivität: ${score}`} style={{ whiteSpace: "nowrap" }}>
      {Array.from({ length: level }, (_, i) => (
        <img key={i} src={climberIcon} alt="" height={18} className="activity-climber" />
      ))}
    </span>
  );
}

/** Upload / replace a member's registration form (multipart), shown in edit mode. */
function RegistrationFormEdit({ member }: { member: MemberOut }) {
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const upload = useApiMutation(
    async (f: File) => {
      const fd = new FormData();
      fd.append("f", f);
      const res = await apiFetch(`${API_BASE}/api/members/${member.id}/registration-form`, {
        method: "POST",
        headers: { Authorization: `Bearer ${getToken()}` },
        body: fd,
      });
      if (!res.ok) {
        let detail: unknown = null;
        try {
          detail = await res.json();
        } catch {
          /* non-JSON error body */
        }
        throw new ApiError(res.status, detail);
      }
      return res.json();
    },
    {
      invalidate: [["members"], ["members", member.id]],
      onSuccess: () => {
        toast.success("Anmeldeformular hochgeladen.");
        setFile(null);
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );
  return (
    <div className="stack">
      {member.registration_form && (
        <a href={documentHref(member.registration_form)} target="_blank" rel="noreferrer">
          Aktuelles Formular öffnen
        </a>
      )}
      <input
        type="file"
        accept="application/pdf,image/jpeg,image/png,image/gif"
        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
      />
      <div className="row-actions">
        <Button
          type="button"
          busy={upload.isPending}
          disabled={!file}
          onClick={() => file && upload.mutate(file)}
        >
          Hochladen
        </Button>
      </div>
    </div>
  );
}

/** Upload / replace / clear a member's photo (multipart), shown in edit mode. */
function MemberImageEdit({ member }: { member: MemberOut }) {
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);

  const upload = useApiMutation(
    async (f: File) => {
      const fd = new FormData();
      fd.append("f", f);
      const res = await apiFetch(`${API_BASE}/api/members/${member.id}/image`, {
        method: "POST",
        headers: { Authorization: `Bearer ${getToken()}` },
        body: fd,
      });
      if (!res.ok) {
        let detail: unknown = null;
        try {
          detail = await res.json();
        } catch {
          /* non-JSON error body */
        }
        throw new ApiError(res.status, detail);
      }
      return res.json();
    },
    {
      invalidate: [["members"], ["members", member.id]],
      onSuccess: () => {
        toast.success("Bild hochgeladen.");
        setFile(null);
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const clear = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/members/{member_id}/image", {
          params: { path: { member_id: member.id } },
        }),
      ),
    {
      invalidate: [["members"], ["members", member.id]],
      onSuccess: () => toast.success("Bild entfernt."),
      onError: (e: Error) => toast.error(e.message),
    },
  );

  return (
    <div className="stack">
      {member.image && (
        <a href={documentHref(member.image)} target="_blank" rel="noreferrer">
          Aktuelles Bild öffnen
        </a>
      )}
      <input
        type="file"
        accept="image/jpeg,image/png,image/gif"
        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
      />
      <div className="field-hint">JPEG, PNG oder GIF, maximal 5 MiB.</div>
      <div className="row-actions">
        <Button
          type="button"
          busy={upload.isPending}
          disabled={!file}
          onClick={() => file && upload.mutate(file)}
        >
          Hochladen
        </Button>
        {member.image && (
          <Button
            type="button"
            variant="ghost"
            busy={clear.isPending}
            onClick={() => clear.mutate(undefined)}
          >
            Entfernen
          </Button>
        )}
      </div>
    </div>
  );
}

/**
 * The draft of the edit form. A member without a DAV membership number gets
 * the section's prefix (`[section] dav_number_prefix`) to complete; left as it
 * is, it is saved as no number (see {@link davBadgeNoToSave}).
 */
function makeMemberDraft(m: MemberOut, davNumberPrefix = "") {
  return {
    prename: m.prename ?? "",
    lastname: m.lastname ?? "",
    email: m.email ?? "",
    alternative_email: m.alternative_email ?? "",
    phone_number: m.phone_number ?? "",
    birth_date: m.birth_date ?? "",
    gender: String(m.gender ?? ""),
    group_ids: m.groups.map((g) => g.id),
    // "" = no linked login account (the field is nullable).
    user_id: String(m.user_id ?? ""),
    join_date: m.join_date ?? "",
    leave_date: m.leave_date ?? "",
    comments: m.comments ?? "",
    legal_guardians: m.legal_guardians ?? "",
    active: m.active ?? false,
    street: m.street ?? "",
    plz: m.plz ?? "",
    town: m.town ?? "",
    address_extra: m.address_extra ?? "",
    country: m.country ?? "",
    iban: m.iban ?? "",
    swimming_badge: m.swimming_badge ?? false,
    climbing_badge: m.climbing_badge ?? "",
    alpine_experience: m.alpine_experience ?? "",
    dav_badge_no: m.dav_badge_no || davNumberPrefix,
    ticket_no: m.ticket_no ?? "",
    allergies: m.allergies ?? "",
    tetanus_vaccination: m.tetanus_vaccination ?? "",
    medication: m.medication ?? "",
    photos_may_be_taken: m.photos_may_be_taken ?? false,
    may_cancel:
      m.may_cancel_appointment_independently === null ||
      m.may_cancel_appointment_independently === undefined
        ? ""
        : String(m.may_cancel_appointment_independently),
    good_conduct_certificate_presented_date: m.good_conduct_certificate_presented_date ?? "",
    has_key: m.has_key ?? false,
    has_free_ticket_gym: m.has_free_ticket_gym ?? false,
    dav_other_section: m.dav_other_section ?? false,
  };
}

type MemberDraft = ReturnType<typeof makeMemberDraft>;

/** The number to save: the prefilled prefix alone, left untouched, is no number. */
function davBadgeNoToSave(m: MemberOut, draft: string, davNumberPrefix: string) {
  return !m.dav_badge_no && draft === davNumberPrefix ? "" : draft;
}
type MemberTextKey =
  | "prename"
  | "lastname"
  | "email"
  | "alternative_email"
  | "phone_number"
  | "birth_date"
  | "street"
  | "plz"
  | "town"
  | "address_extra"
  | "country"
  | "iban"
  | "join_date"
  | "leave_date"
  | "dav_badge_no"
  | "ticket_no"
  | "climbing_badge"
  | "legal_guardians"
  | "tetanus_vaccination"
  | "good_conduct_certificate_presented_date";
type MemberAreaKey = "comments" | "alpine_experience" | "allergies" | "medication";
type MemberBoolKey =
  | "active"
  | "swimming_badge"
  | "photos_may_be_taken"
  | "has_key"
  | "has_free_ticket_gym"
  | "dav_other_section";

/* --- list ----------------------------------------------------------------
 * Full parity with the Django MemberAdmin changelist: all list_display columns
 * (name, birth date, age, groups, email, phone, echoed, comments, activity),
 * search (prename/lastname/email), filters (echoed, group), sortable headers,
 * default ordering by lastname. This is the reference list for the SPA. */

function MembersList() {
  const { capable } = usePermissions();
  const { when } = useHiddenFields();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const query = useMembers();
  const rows = query.data ?? [];

  const groupOptions = useMemo(() => {
    const names = new Set<string>();
    rows.forEach((m) => m.groups.forEach((g) => names.add(g)));
    return [...names].sort().map((g) => ({ value: g, label: g }));
  }, [rows]);

  const config: ListViewConfig<MemberBrief> = useMemo(
    () => ({
      search: (m) => [m.name, m.email, m.phone_number],
      filters: [
        {
          key: "echoed",
          label: "Echo",
          options: [
            { value: "yes", label: "Ja" },
            { value: "no", label: "Nein" },
          ],
          match: (m, v) => (v === "yes") === Boolean(m.echoed),
        },
        {
          key: "group",
          label: "Gruppe",
          options: groupOptions,
          match: (m, v) => m.groups.includes(v),
        },
      ],
      sort: {
        lastname: (m) => m.lastname,
        birth_date: (m) => m.birth_date,
        age: (m) => m.age,
        email: (m) => m.email,
        phone: (m) => m.phone_number,
        echoed: (m) => m.echoed,
        activity: (m) => m.activity_score,
      },
      defaultSort: { key: "lastname", dir: "asc" },
    }),
    [groupOptions],
  );

  const view = useListView(rows, config);
  const selection = useRowSelection<number>();
  const selectedMembers = useMemo(
    () => rows.filter((m) => selection.selected.has(m.id)),
    [rows, selection.selected],
  );

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Teilnehmende" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={
          capable("create_member") && (
            <Button onClick={() => setCreating(true)}>Neues Mitglied</Button>
          )
        }
      />
      {creating && (
        <Modal title="Neues Mitglied" onClose={() => setCreating(false)}>
          <MemberCreateForm onDone={() => setCreating(false)} />
        </Modal>
      )}
      <ListToolbar view={view} />
      {selection.count > 0 && (
        <MemberBulkActions members={selectedMembers} onDone={selection.clear} />
      )}
      <QueryBoundary query={query} empty="Keine Teilnehmende sichtbar.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(m) => m.id}
            onRowClick={(m) => navigate(`/kompass/members/${m.id}`)}
            // Listing a member does not imply opening them.
            rowOpens={(m) => allows(m, "view")}
            sort={view.sort}
            onSort={view.toggleSort}
            selection={{
              selected: selection.selected as Set<string | number>,
              onToggle: (k) => selection.toggle(Number(k)),
              onToggleAll: (keys) => selection.toggleAll(keys.map(Number)),
            }}
            columns={[
              { header: "Name", cell: (m) => m.name, sortKey: "lastname" },
              // A hidden field's column is left out, and the age with the birth date.
              ...when<Column<MemberBrief>>(
                "member",
                "birth_date",
                { header: "Geburtsdatum", cell: (m) => m.birth_date ?? "—", sortKey: "birth_date" },
                { header: "Alter", cell: (m) => m.age ?? "—", sortKey: "age" },
              ),
              { header: "Gruppen", cell: (m) => m.groups.join(", ") || "—" },
              { header: "E-Mail", cell: (m) => m.email || "—", sortKey: "email" },
              ...when<Column<MemberBrief>>("member", "phone_number", {
                header: "Telefon",
                cell: (m) => m.phone_number || "—",
                sortKey: "phone",
              }),
              ...when<Column<MemberBrief>>("member", "echoed", {
                header: "Echo",
                cell: (m) => (m.echoed ? <Badge tone="success">Ja</Badge> : "—"),
                sortKey: "echoed",
              }),
              ...when<Column<MemberBrief>>("member", "comments", {
                header: "Kommentar",
                cell: (m) => m.comments || "—",
              }),
              {
                header: "Aktivität",
                cell: (m) => activityClimbers(m.activity_score),
                sortKey: "activity",
              },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- bulk actions ---------------------------------------------------------
 * The Django changelist's ``MemberAdmin.actions``: request an echo from, invite
 * as users, or unconfirm the selected members, plus ``create_object_from``,
 * which builds a note list / excursion / message / crisis-intervention list out
 * of the selection or adds it to an existing note list / excursion / message.
 * A new excursion or message opens its create form pre-filled through
 * ``?members=``, as the admin's add forms were. */

/** "1 Teilnehmer*in" or "2 Teilnehmende". */
const participants = (n: number) => (n === 1 ? "1 Teilnehmer*in" : `${n} Teilnehmende`);
/** The same after "von": "1 Teilnehmer*in" or "2 Teilnehmenden". */
const ofParticipants = (n: number) => (n === 1 ? "1 Teilnehmer*in" : `${n} Teilnehmenden`);

function MemberBulkActions({ members, onDone }: { members: MemberBrief[]; onDone: () => void }) {
  const toast = useToast();
  const navigate = useNavigate();
  const confirm = useConfirmDialog();
  const { can, capable } = usePermissions();
  const [crisisOpen, setCrisisOpen] = useState(false);
  const [addOpen, setAddOpen] = useState(false);
  const ids = members.map((m) => m.id);
  const names = members.map((m) => m.name).join(", ");

  /** Runs `call` for every selected member, reporting how many succeeded. */
  const bulk = useApiMutation(
    async (a: { call: (id: number) => Promise<unknown>; success: (n: number) => string }) => {
      let ok = 0;
      const failures: string[] = [];
      for (const m of members) {
        try {
          await a.call(m.id);
          ok += 1;
        } catch (e) {
          // Every failing call rejects through unwrap()/apiFetch, which only ever
          // throw Error subclasses (ApiError, NetworkError) — never anything else.
          failures.push(`${m.name}: ${(e as Error).message}`);
        }
      }
      return { ok, failures, success: a.success };
    },
    {
      invalidate: [["members"], ["registrations"]],
      markStale: [queryKeys.groups()],
      onSuccess: (r: { ok: number; failures: string[]; success: (n: number) => string }) => {
        if (r.ok) toast.success(r.success(r.ok));
        // Report the failures too — a partial run must not look like a success.
        if (r.failures.length) toast.error(r.failures.join(" · "));
        onDone();
      },
      // The loop above never rethrows, so this mutation's fn never rejects.
    },
  );

  const run = async (
    label: string,
    question: string,
    success: (n: number) => string,
    call: (id: number) => Promise<unknown>,
    danger = false,
  ) => {
    if (await confirm({ title: label, message: question, confirmLabel: label, danger }))
      bulk.mutate({ call, success });
  };

  const createNoteList = useApiMutation(
    async () => {
      const list = await unwrap(
        client.POST("/api/members/note-lists", {
          body: { title: `Liste (${participants(members.length)})`, date: null },
        }),
      );
      await unwrap(
        client.POST("/api/members/selection/add", {
          body: { kind: "note_list", target_id: list.id, member_ids: ids },
        }),
      );
      return list;
    },
    {
      invalidate: [["note-lists"]],
      onSuccess: (list: { id: number }) => {
        toast.success("Notizliste aus der Auswahl angelegt.");
        onDone();
        navigate(`/kompass/notelists/${list.id}`);
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  return (
    <div className="bulk-bar">
      <span className="bulk-count">{members.length} ausgewählt</span>
      <Menu label="Aktionen für Auswahl">
        {can("members.change_global_member") && (
          <Button
            type="button"
            variant="ghost"
            busy={bulk.isPending}
            onClick={() =>
              run(
                "Echo anfordern",
                `${participants(members.length)} per E-Mail auffordern, ihre Daten zu prüfen? (${names})`,
                (n) => `Rückmeldung von ${ofParticipants(n)} angefordert.`,
                (id) =>
                  unwrap(
                    client.POST("/api/members/{member_id}/request-echo", {
                      params: { path: { member_id: id } },
                    }),
                  ),
              )
            }
          >
            Echo anfordern
          </Button>
        )}
        {can("members.may_invite_as_user") && (
          <Button
            type="button"
            variant="ghost"
            busy={bulk.isPending}
            onClick={() =>
              run(
                "Als Nutzer*in einladen",
                `${participants(members.length)} einladen, einen Kompass-Zugang anzulegen?`,
                (n) => (n === 1 ? "1 Einladung verschickt." : `${n} Einladungen verschickt.`),
                (id) =>
                  unwrap(
                    client.POST("/api/members/{member_id}/invite-as-user", {
                      params: { path: { member_id: id } },
                    }),
                  ),
              )
            }
          >
            Als Nutzer*in einladen
          </Button>
        )}
        {capable("create_note_list") && can("members.change_membernotelist") && (
          <Button
            type="button"
            variant="ghost"
            busy={createNoteList.isPending}
            onClick={() => createNoteList.mutate(undefined)}
          >
            Notizliste aus Auswahl
          </Button>
        )}
        {capable("create_excursion") && (
          <Button
            type="button"
            variant="ghost"
            onClick={() => navigate(`/kompass/excursions${memberSelectionSearch(ids)}`)}
          >
            Ausfahrt aus Auswahl
          </Button>
        )}
        {capable("create_message") && (
          <Button
            type="button"
            variant="ghost"
            onClick={() => navigate(`/kompass/mailer/messages/new${memberSelectionSearch(ids)}`)}
          >
            Nachricht an Auswahl
          </Button>
        )}
        {SELECTION_KINDS.some((k) => can(k.permission)) && (
          <Button type="button" variant="ghost" onClick={() => setAddOpen(true)}>
            Zu Bestehendem hinzufügen
          </Button>
        )}
        {/* The admin offered it with add_global_freizeit, the guard of
            create_excursion. */}
        {capable("create_excursion") && (
          <Button type="button" variant="ghost" onClick={() => setCrisisOpen(true)}>
            Kriseninterventionsliste
          </Button>
        )}
        {can("members.change_global_member") && (
          <Button
            type="button"
            variant="danger"
            busy={bulk.isPending}
            onClick={() =>
              run(
                "Bestätigung aufheben",
                `Die Bestätigung von ${ofParticipants(members.length)} aufheben? Sie werden wieder zu offenen Registrierungen.`,
                (n) =>
                  n === 1 ? "1 Bestätigung aufgehoben." : `${n} Bestätigungen aufgehoben.`,
                (id) =>
                  unwrap(
                    client.POST("/api/members/{member_id}/unconfirm", {
                      params: { path: { member_id: id } },
                    }),
                  ),
                true,
              )
            }
          >
            Bestätigung aufheben
          </Button>
        )}
      </Menu>
      <Button type="button" variant="ghost" onClick={onDone}>
        Auswahl aufheben
      </Button>
      {crisisOpen && (
        <CrisisInterventionListModal members={members} onClose={() => setCrisisOpen(false)} />
      )}
      {addOpen && (
        <AddToExistingModal
          members={members}
          onClose={() => setAddOpen(false)}
          onDone={() => {
            setAddOpen(false);
            onDone();
          }}
        />
      )}
    </div>
  );
}

/** The kinds a selection can be added to, with the permission offering each
 *  (``create_object_from``'s choices), what the added members are called
 *  there (one, many) and the page of an entry. */
const SELECTION_KINDS: {
  kind: SelectionKind;
  label: string;
  permission: string;
  added: [string, string];
  page: (id: number) => string;
}[] = [
  {
    kind: "note_list",
    label: "Notizliste",
    permission: "members.add_membernotelist",
    added: ["Teilnehmer*in", "Teilnehmende"],
    page: (id) => `/kompass/notelists/${id}`,
  },
  {
    kind: "excursion",
    label: "Ausfahrt",
    permission: "members.add_global_freizeit",
    added: ["Teilnehmer*in", "Teilnehmende"],
    page: (id) => `/kompass/excursions/${id}`,
  },
  {
    kind: "message",
    label: "Nachricht",
    permission: "mailer.add_global_message",
    added: ["Empfänger*in", "Empfänger*innen"],
    page: (id) => `/kompass/mailer/messages/${id}`,
  },
];

/** ``create_object_from``'s "add to existing": pick a kind, then one of the
 *  entries the server says the user may change (messages: unsent ones). */
function AddToExistingModal({
  members,
  onClose,
  onDone,
}: {
  members: MemberBrief[];
  onClose: () => void;
  onDone: () => void;
}) {
  const toast = useToast();
  const navigate = useNavigate();
  const targetsQuery = useApiQuery(["members", "selection-targets"], () =>
    unwrap(client.GET("/api/members/selection/targets")),
  );
  const [kind, setKind] = useState("");
  const [entry, setEntry] = useState("");

  const add = useApiMutation(
    () =>
      unwrap(
        client.POST("/api/members/selection/add", {
          body: {
            kind: kind as SelectionKind,
            target_id: Number(entry),
            member_ids: members.map((m) => m.id),
          },
        }),
      ),
    {
      invalidate: [["note-lists"], queryKeys.excursions(), queryKeys.messages()],
      markStale: [queryKeys.members()],
      onSuccess: (r: SelectionAddOut) => {
        const meta = SELECTION_KINDS.find((k) => k.kind === r.kind)!;
        const [one, many] = meta.added;
        toast.success(`${r.count} ${r.count === 1 ? one : many} zur ${meta.label} hinzugefügt.`);
        onDone();
        navigate(meta.page(r.target_id));
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  return (
    <Modal title="Zu Bestehendem hinzufügen" onClose={onClose}>
      <QueryBoundary query={targetsQuery}>
        {(targets: SelectionTargetOut[]) => {
          const entries = targets.find((t) => t.kind === kind)?.entries ?? [];
          return (
            <form
              className="stack"
              onSubmit={(e) => {
                e.preventDefault();
                add.mutate(undefined);
              }}
            >
              <p className="fieldset-help">
                Die {members.length} ausgewählten Teilnehmenden hinzufügen. Wer schon darauf steht,
                bleibt unverändert.
              </p>
              <Field label="Art">
                <Select
                  value={kind}
                  onChange={(v) => {
                    setKind(v);
                    setEntry("");
                  }}
                  options={targets.map((t) => ({
                    value: t.kind,
                    label: SELECTION_KINDS.find((k) => k.kind === t.kind)!.label,
                  }))}
                  placeholder="Art wählen …"
                />
              </Field>
              {kind && (
                <Field label="Eintrag">
                  {entries.length ? (
                    <Select
                      value={entry}
                      onChange={setEntry}
                      options={entries.map((e) => ({ value: e.id, label: e.display }))}
                      placeholder="Eintrag wählen …"
                    />
                  ) : (
                    <p className="fieldset-help">Keine Einträge, die du ändern darfst.</p>
                  )}
                </Field>
              )}
              <div className="row-actions">
                <Button type="submit" busy={add.isPending} disabled={!entry}>
                  Hinzufügen
                </Button>
                <Button type="button" variant="ghost" onClick={onClose}>
                  Abbrechen
                </Button>
              </div>
            </form>
          );
        }}
      </QueryBoundary>
    </Modal>
  );
}

/** The admin's ad-hoc crisis intervention list over a free member selection
 *  (``MemberAdmin.create_crisis_intervention_list_view``). */
function CrisisInterventionListModal({
  members,
  onClose,
}: {
  members: MemberBrief[];
  onClose: () => void;
}) {
  const toast = useToast();
  const [form, setForm] = useState({
    activity: "",
    place: "",
    start_date: "",
    end_date: "",
    description: "",
  });
  // The admin form's "Youth leaders" and "Groups" (CrisisInterventionListForm):
  // they appear in the list's head as the staff and the groups.
  const [youthLeaderIds, setYouthLeaderIds] = useState<number[]>([]);
  const [groupIds, setGroupIds] = useState<number[]>([]);
  const membersQuery = useMembers();
  const groupsQuery = useGroups();
  const memberOptions = useMemo(
    () => (membersQuery.data ?? []).map((m) => ({ value: m.id, label: m.name })),
    [membersQuery.data],
  );
  const groupOptions = useMemo(
    () => (groupsQuery.data ?? []).map((g) => ({ value: g.id, label: g.name })),
    [groupsQuery.data],
  );
  const [busy, setBusy] = useState(false);

  const complete = form.activity.trim() && form.place.trim() && form.start_date && form.end_date;

  return (
    <Modal title="Kriseninterventionsliste erstellen" onClose={onClose}>
      <form
        className="stack"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await downloadArtifact("/api/members/documents/crisis-intervention-list", {
              method: "POST",
              body: {
                ...form,
                member_ids: members.map((m) => m.id),
                youth_leader_ids: youthLeaderIds,
                group_ids: groupIds,
              },
              filename: `Kriseninterventionsliste_${form.activity || "Aktivitaet"}.pdf`,
            });
            onClose();
          } catch (err) {
            // downloadArtifact only ever rejects with an ApiError or a NetworkError.
            toast.error((err as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <p className="fieldset-help">
          Für die {members.length} ausgewählten Teilnehmenden. Die Angaben erscheinen im Kopf der
          Liste.
        </p>
        <Field label="Aktivität *">
          <input
            value={form.activity}
            onChange={(e) => setForm({ ...form, activity: e.target.value })}
            required
          />
        </Field>
        <Field label="Ort *">
          <input
            value={form.place}
            onChange={(e) => setForm({ ...form, place: e.target.value })}
            required
          />
        </Field>
        <Field label="Von *">
          <input
            type="date"
            value={form.start_date}
            onChange={(e) => setForm({ ...form, start_date: e.target.value })}
            required
          />
        </Field>
        <Field label="Bis *">
          <input
            type="date"
            value={form.end_date}
            onChange={(e) => setForm({ ...form, end_date: e.target.value })}
            required
          />
        </Field>
        <Field label="Beschreibung">
          <textarea
            value={form.description}
            onChange={(e) => setForm({ ...form, description: e.target.value })}
          />
        </Field>
        <Field label="Jugendleiter*innen">
          <MultiSelect
            options={memberOptions}
            selected={youthLeaderIds}
            onChange={setYouthLeaderIds}
            placeholder="Jugendleiter*in hinzufügen…"
            searchable
          />
        </Field>
        <Field label="Gruppen">
          <MultiSelect
            options={groupOptions}
            selected={groupIds}
            onChange={setGroupIds}
            placeholder="Gruppe hinzufügen…"
            searchable
          />
        </Field>
        <div className="row-actions">
          <Button type="submit" busy={busy} disabled={!complete}>
            PDF erzeugen
          </Button>
          <Button type="button" variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/* --- create -------------------------------------------------------------- */

function MemberCreateForm({ onDone }: { onDone: () => void }) {
  const navigate = useNavigate();
  const toast = useToast();
  const { can } = usePermissions();
  // Groups on create are gated server-side (may_change_member_group), as the
  // admin's add form shows them read-only without it.
  const mayChangeGroups = can("members.may_change_member_group");
  const { shown } = useHiddenFields();
  const [prename, setPrename] = useState("");
  const [lastname, setLastname] = useState("");
  const [gender, setGender] = useState("");
  const [email, setEmail] = useState("");
  const [birthDate, setBirthDate] = useState("");
  const [phoneNumber, setPhoneNumber] = useState("");
  const [groupIds, setGroupIds] = useState<number[]>([]);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  const enumsQuery = useApiQuery(["members", "enums"], () =>
    unwrap(client.GET("/api/members/enums")),
  );
  const groupsQuery = useGroups({ enabled: mayChangeGroups });
  const genderChoices = enumsQuery.data?.gender ?? [];
  const groups: GroupOut[] = groupsQuery.data ?? [];

  const mutation = useApiMutation<MemberOut, MemberCreate>(
    (body: MemberCreate) => unwrap(client.POST("/api/members/", { body })),
    {
      invalidate: [["members"]],
      onSuccess: (created: MemberOut) => {
        toast.success("Mitglied angelegt.");
        onDone();
        navigate(`/kompass/members/${created.id}`);
      },
      onError: (e: Error) => {
        if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
        toast.error(e.message);
      },
    },
  );

  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        mutation.mutate({
          prename,
          lastname,
          gender: Number(gender),
          email: email || null,
          birth_date: birthDate || null,
          phone_number: phoneNumber || null,
          group_ids: mayChangeGroups ? groupIds : [],
        });
      }}
    >
      <Field label="Vorname">
        <input value={prename} onChange={(e) => setPrename(e.target.value)} required />
        {fieldErrors.prename && <div className="field-error">{fieldErrors.prename.join(" ")}</div>}
      </Field>
      <Field label="Nachname">
        <input value={lastname} onChange={(e) => setLastname(e.target.value)} required />
        {fieldErrors.lastname && (
          <div className="field-error">{fieldErrors.lastname.join(" ")}</div>
        )}
      </Field>
      <Field label="Geschlecht">
        <Select
          value={gender}
          onChange={(v) => setGender(v)}
          options={genderChoices.map((c: EnumChoice) => ({
            value: String(c.value),
            label: c.label,
          }))}
          placeholder="Geschlecht wählen …"
        />
        {fieldErrors.gender && <div className="field-error">{fieldErrors.gender.join(" ")}</div>}
      </Field>
      <Field label="E-Mail">
        <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        {fieldErrors.email && <div className="field-error">{fieldErrors.email.join(" ")}</div>}
      </Field>
      {shown("member", "birth_date") && (
        <Field label="Geburtsdatum">
          <input type="date" value={birthDate} onChange={(e) => setBirthDate(e.target.value)} />
          {fieldErrors.birth_date && (
            <div className="field-error">{fieldErrors.birth_date.join(" ")}</div>
          )}
        </Field>
      )}
      {shown("member", "phone_number") && (
        <Field label="Telefon">
          <input value={phoneNumber} onChange={(e) => setPhoneNumber(e.target.value)} />
          {fieldErrors.phone_number && (
            <div className="field-error">{fieldErrors.phone_number.join(" ")}</div>
          )}
        </Field>
      )}
      {mayChangeGroups && (
        <Field group label="Gruppen">
          <MultiSelect
            options={groups.map((g) => ({ value: g.id, label: g.name }))}
            selected={groupIds}
            onChange={(ids) => setGroupIds(ids)}
            placeholder="Gruppe hinzufügen"
          />
          {fieldErrors.group_ids && (
            <div className="field-error">{fieldErrors.group_ids.join(" ")}</div>
          )}
        </Field>
      )}
      <div className="row-actions">
        <Button type="submit" busy={mutation.isPending} disabled={gender === ""}>
          Anlegen
        </Button>
        <Button type="button" variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}

/* --- detail + edit + actions -------------------------------------------- */

function MemberDetailPage() {
  const { id } = useParams();
  const memberId = Number(id);
  const [sp] = useSearchParams();
  const groupId = sp.get("group");
  const query = useApiQuery(queryKeys.member(memberId), () => fetchMember(memberId));
  const groupQuery = useApiQuery(
    ["groups", Number(groupId)],
    () =>
      unwrap(
        client.GET("/api/members/groups/{group_id}", {
          params: { path: { group_id: Number(groupId) } },
        }),
      ),
    { enabled: Boolean(groupId) },
  );
  const memberName = query.data?.name ?? "Teilnehmende";
  // Breadcrumb trail: from the group members view when a ?group is carried,
  // otherwise from the flat members list.
  const crumbs: Crumb[] = groupId
    ? [
        { label: "Gruppen", to: "/kompass/groups" },
        { label: groupQuery.data?.name ?? "Gruppe", to: `/kompass/groups/${groupId}/members` },
        { label: memberName },
      ]
    : [{ label: "Teilnehmende", to: "/kompass/members" }, { label: memberName }];

  return (
    <>
      <MemberInlinesPrefetch memberId={memberId} />
      <QueryBoundary query={query}>
        {(member: MemberOut) => <MemberDetailBody member={member} crumbs={crumbs} />}
      </QueryBoundary>
    </>
  );
}

/** Starts the requests of every inline on the member page alongside the member
 *  itself — they need nothing but the id from the URL — instead of only once
 *  the member has loaded and the inlines mount. Renders nothing; the inlines
 *  read the same cache entries. */
function MemberInlinesPrefetch({ memberId }: { memberId: number }) {
  // A malformed id in the URL leaves the page to report the missing member.
  const opts = { enabled: Number.isFinite(memberId) };
  const { canAny } = usePermissions();
  useApiQuery(
    queryKeys.memberEmergencyContacts(memberId),
    () => fetchEmergencyContacts(memberId),
    opts,
  );
  useApiQuery(queryKeys.memberDocuments(memberId), () => fetchMemberDocuments(memberId), opts);
  useApiQuery(queryKeys.memberTrainings(memberId), () => fetchMemberTrainings(memberId), opts);
  // The access list is only readable with the PermissionMember model permission.
  useApiQuery(queryKeys.memberPermissions(memberId), () => fetchPermissionMembers(memberId), {
    enabled:
      opts.enabled && canAny("members.view_permissionmember", "members.change_permissionmember"),
  });
  useTrainingCategories(opts);
  return null;
}

/** Members of a single group (group-based navigation). Rows carry the group in
 *  the query string so the member detail breadcrumb reflects the trail. */
function MembersOfGroup() {
  const { groupId } = useParams();
  const gid = Number(groupId);
  const navigate = useNavigate();
  const groupQuery = useApiQuery(["groups", gid], () =>
    unwrap(client.GET("/api/members/groups/{group_id}", { params: { path: { group_id: gid } } })),
  );
  const membersQuery = useMembers();
  const groupName = groupQuery.data?.name;
  const rows = (membersQuery.data ?? []).filter(
    (m) => groupName !== undefined && m.groups.includes(groupName),
  );

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Gruppen", to: "/kompass/groups" }, { label: groupName ?? "Gruppe" }]}
        subtitle={`${rows.length} Teilnehmende`}
        actions={
          <>
            <Button variant="ghost" onClick={() => history.back()}>
              Zurück
            </Button>
            {allows(groupQuery.data, "view") && (
              <Button variant="ghost" onClick={() => navigate(`/kompass/groups/${gid}`)}>
                Gruppe bearbeiten
              </Button>
            )}
          </>
        }
      />
      <QueryBoundary query={membersQuery} empty="Keine Teilnehmende in dieser Gruppe.">
        {() => (
          <DataTable
            rows={rows}
            rowKey={(m) => m.id}
            onRowClick={(m) => navigate(`/kompass/members/${m.id}?group=${gid}`)}
            rowOpens={(m) => allows(m, "view")}
            columns={[
              { header: "Name", cell: (m) => m.name },
              { header: "Vorname", cell: (m) => m.prename },
              { header: "Nachname", cell: (m) => m.lastname },
              { header: "E-Mail", cell: (m) => m.email || "—" },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

function MemberDetailBody({ member, crumbs }: { member: MemberOut; crumbs: Crumb[] }) {
  const navigate = useNavigate();
  const confirm = useConfirmDialog();
  const { can, canAny } = usePermissions();
  const hidden = useHiddenFields();
  const removeMutation = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/members/{member_id}", { params: { path: { member_id: member.id } } }),
      ),
    {
      invalidate: [["members"]],
      markStale: [queryKeys.groups()],
      onSuccess: () => {
        toast.success("Mitglied gelöscht.");
        navigate("/kompass/members");
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const toast = useToast();
  // Attach recovered model help_text to each row by its backend field name.
  const withHints = useRowHints();
  // Recovered admin inline `description` intros for the related-object sections.
  const sectionHelp = useSectionHelp();
  // Every section this is called with below has an entry in the static
  // SECTION_HELP map, so `sectionHelp` never actually returns undefined here.
  const sectionNote = (section: string) => (
    <p className="fieldset-help">{sectionHelp(section)}</p>
  );
  const [editing, setEditing] = useState(false);
  const davNumberPrefix = useSite().dav_number_prefix;
  const [form, setForm] = useState(() => makeMemberDraft(member, davNumberPrefix));
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  const enumsQuery = useApiQuery(
    ["members", "enums"],
    () => unwrap(client.GET("/api/members/enums")),
    { enabled: editing },
  );
  // Changing a member's groups is gated server-side (may_change_member_group);
  // without it the row stays read-only and the group options are never fetched.
  const mayChangeGroups = can("members.may_change_member_group");
  const groupsQuery = useGroups({ enabled: editing && mayChangeGroups });
  // The "Nutzer*in" link is gated per field, exactly as in the admin; without the
  // permission the row stays read-only and its options are never fetched (the
  // endpoint would refuse them anyway).
  const maySetAuthUser = can("members.may_set_auth_user");
  // The admin hid the organisational fieldset without this permission, and the
  // API sends its fields as null; the tab is left out and its fields never sent.
  const mayChangeOrganizationals = can("members.may_change_organizationals");
  const authUsersQuery = useApiQuery(
    ["members", "auth-users"],
    () => unwrap(client.GET("/api/members/auth-users")),
    { enabled: editing && maySetAuthUser },
  );
  const genderChoices = enumsQuery.data?.gender ?? [];
  const groups: GroupOut[] = groupsQuery.data ?? [];
  const authUsers: AuthUserBrief[] = authUsersQuery.data ?? [];

  const mutation = useApiMutation<MemberOut, MemberUpdate>(
    (body: MemberUpdate) =>
      unwrap(
        client.PATCH("/api/members/{member_id}", {
          params: { path: { member_id: member.id } },
          body,
        }),
      ),
    // A renamed Jugendleiter shows in the groups list too.
    { invalidate: [["members"], ["members", member.id]], markStale: [queryKeys.groups()] },
  );

  // Inline editors (Notfallkontakte / Dokumente / Ausbildungen / Berechtigungen)
  // stage their changes and register a flush; the main Save applies the member
  // PATCH and then every inline flush, so there is no separate per-inline save.
  const { getRegistrar, runFlushes } = useFlushRegistry();
  const [saving, setSaving] = useState(false);

  function startEditing() {
    // Re-sync the draft from the (possibly refetched) member before editing.
    setForm(makeMemberDraft(member, davNumberPrefix));
    setFieldErrors({});
    setEditing(true);
  }

  function setField<K extends keyof MemberDraft>(key: K, value: MemberDraft[K]) {
    setForm((f) => {
      const next = { ...f };
      next[key] = value;
      return next;
    });
  }

  const text = (key: MemberTextKey, type = "text") => (
    <input type={type} value={form[key]} onChange={(e) => setField(key, e.target.value)} />
  );
  const area = (key: MemberAreaKey) => (
    <textarea value={form[key]} onChange={(e) => setField(key, e.target.value)} />
  );
  const check = (key: MemberBoolKey) => (
    <input type="checkbox" checked={form[key]} onChange={(e) => setField(key, e.target.checked)} />
  );

  const genderEdit = (
    <Select
      value={form.gender}
      onChange={(v) => setField("gender", v)}
      options={genderChoices.map((c: EnumChoice) => ({ value: String(c.value), label: c.label }))}
      placeholder="Geschlecht wählen …"
    />
  );

  const groupEdit = (
    <MultiSelect
      options={groups.map((g) => ({ value: g.id, label: g.name }))}
      selected={form.group_ids}
      onChange={(ids) => setField("group_ids", ids)}
      placeholder="Gruppe hinzufügen"
    />
  );

  const userEdit = (
    <Select
      value={form.user_id}
      onChange={(v) => setField("user_id", v)}
      options={authUsers.map((u) => ({
        value: u.id,
        // An account linked to someone else cannot be linked again
        // (one-to-one), so the option warns before the save 422s. Whose it is
        // stays unsaid — the API does not tell us, on purpose. The member's own
        // account is "taken" by this very member, so it is not marked.
        label:
          u.taken && u.id !== member.user_id ? `${u.username} (bereits verknüpft)` : u.username,
      }))}
      allowEmpty
      emptyLabel="Kein Nutzerkonto"
      placeholder="Nutzerkonto wählen …"
    />
  );

  const mayCancelEdit = (
    <Select
      value={form.may_cancel}
      onChange={(v) => setField("may_cancel", v)}
      options={[
        { value: "true", label: "Ja" },
        { value: "false", label: "Nein" },
      ]}
      allowEmpty
      emptyLabel="Unbekannt"
      placeholder="Unbekannt"
    />
  );

  const mainRows: DetailRow[] = [
    { label: "Name", value: member.name },
    { label: "Vorname", value: member.prename, edit: text("prename"), field: "prename" },
    { label: "Nachname", value: member.lastname, edit: text("lastname"), field: "lastname" },
    { label: "E-Mail", value: member.email || "—", edit: text("email"), field: "email" },
    {
      label: "Alternative E-Mail",
      value: member.alternative_email || "—",
      edit: text("alternative_email"),
      field: "alternative_email",
    },
    {
      label: "Telefon",
      value: member.phone_number || "—",
      edit: text("phone_number"),
      field: "phone_number",
    },
    {
      label: "Geburtsdatum",
      value: formatDate(member.birth_date),
      edit: text("birth_date", "date"),
      field: "birth_date",
    },
    // Derived from the birth date, so hidden with it.
    ...hidden.when<DetailRow>("member", "birth_date", { label: "Alter", value: member.age ?? "—" }),
    {
      label: "Geschlecht",
      value: member.gender_display || member.gender_str,
      edit: genderEdit,
      field: "gender",
    },
    {
      label: "Gruppen",
      value: member.groups.length ? member.groups.map((g) => g.name).join(", ") : "—",
      edit: mayChangeGroups ? groupEdit : undefined,
      field: "group",
    },
    {
      label: "Anmeldeformular",
      value: member.registration_form ? (
        <a href={documentHref(member.registration_form)} target="_blank" rel="noreferrer">
          Öffnen
        </a>
      ) : (
        "—"
      ),
      edit: <RegistrationFormEdit member={member} />,
      field: "registration_form",
    },
    {
      label: "Bild",
      value: member.image ? (
        <a href={documentHref(member.image)} target="_blank" rel="noreferrer">
          Öffnen
        </a>
      ) : (
        "—"
      ),
      edit: <MemberImageEdit member={member} />,
      field: "image",
    },
    {
      label: "Eintrittsdatum",
      value: formatDate(member.join_date),
      edit: text("join_date", "date"),
      field: "join_date",
    },
    {
      label: "Austrittsdatum",
      value: formatDate(member.leave_date),
      edit: text("leave_date", "date"),
      field: "leave_date",
    },
    {
      label: "Kommentare",
      value: member.comments || "—",
      edit: area("comments"),
      field: "comments",
    },
    {
      label: "Erziehungsberechtigte",
      value: member.legal_guardians || "—",
      edit: text("legal_guardians"),
      field: "legal_guardians",
    },
    { label: "Aktiv", value: boolBadge(member.active), edit: check("active"), field: "active" },
    { label: "Echo erhalten", value: boolBadge(member.echoed), field: "echoed" },
    // Hidden without the field permission, as in the admin (the API sends null).
    ...(maySetAuthUser
      ? [{ label: "Nutzer*in", value: member.user_display || "—", edit: userEdit, field: "user" }]
      : []),
    { label: "Newsletter", value: boolBadge(member.gets_newsletter), field: "gets_newsletter" },
    { label: "Bestätigt", value: boolBadge(member.confirmed), field: "confirmed" },
  ];

  const contactRows: DetailRow[] = [
    {
      label: "Straße und Hausnummer",
      value: member.street || "—",
      edit: text("street"),
      field: "street",
    },
    { label: "PLZ", value: member.plz || "—", edit: text("plz"), field: "plz" },
    { label: "Ort", value: member.town || "—", edit: text("town"), field: "town" },
    {
      label: "Adresszusatz",
      value: member.address_extra || "—",
      edit: text("address_extra"),
      field: "address_extra",
    },
    { label: "Land", value: member.country || "—", edit: text("country"), field: "country" },
    {
      label: "IBAN",
      value: member.iban ? (
        <>
          {member.iban}{" "}
          {member.iban_valid ? (
            <Badge tone="success">gültig</Badge>
          ) : (
            <Badge tone="danger">ungültig</Badge>
          )}
        </>
      ) : (
        "—"
      ),
      edit: text("iban"),
      field: "iban",
    },
  ];

  const skillsRows: DetailRow[] = [
    {
      label: "Schwimmabzeichen",
      value: boolBadge(member.swimming_badge),
      edit: check("swimming_badge"),
      field: "swimming_badge",
    },
    {
      label: "Kletterabzeichen",
      value: member.climbing_badge || "—",
      edit: text("climbing_badge"),
      field: "climbing_badge",
    },
    {
      label: "Alpine Erfahrung",
      value: member.alpine_experience || "—",
      edit: area("alpine_experience"),
      field: "alpine_experience",
    },
    {
      label: "Ausflüge",
      value: member.activities.length
        ? member.activities.map((a) => a.name || a.code).join(", ")
        : "—",
    },
  ];

  const othersRows: DetailRow[] = [
    {
      label: "DAV-Ausweisnummer",
      value: member.dav_badge_no || "—",
      edit: text("dav_badge_no"),
      field: "dav_badge_no",
    },
    {
      // Set by the section's office through the link of its daily digest, or
      // with the action "DAV-Mitgliedschaft bestätigen"; cleared when the
      // number changes. Read-only here, and hidden with the number.
      field: "dav_badge_no",
      label: "DAV-Mitgliedschaft bestätigt",
      value: member.dav_badge_confirmed_date ? (
        <Badge tone="success">am {formatDate(member.dav_badge_confirmed_date)}</Badge>
      ) : (
        "—"
      ),
    },
    {
      label: "Ticketnummer",
      value: member.ticket_no || "—",
      edit: text("ticket_no"),
      field: "ticket_no",
    },
    {
      label: "Allergien",
      value: member.allergies || "—",
      edit: area("allergies"),
      field: "allergies",
    },
    {
      label: "Tetanusimpfung",
      value: member.tetanus_vaccination || "—",
      edit: text("tetanus_vaccination"),
      field: "tetanus_vaccination",
    },
    {
      label: "Medikamente",
      value: member.medication || "—",
      edit: area("medication"),
      field: "medication",
    },
    {
      label: "Fotos dürfen gemacht werden",
      value: boolBadge(member.photos_may_be_taken),
      edit: check("photos_may_be_taken"),
      field: "photos_may_be_taken",
    },
    {
      label: "Darf Termine selbstständig absagen",
      value: boolBadge(member.may_cancel_appointment_independently),
      edit: mayCancelEdit,
      field: "may_cancel_appointment_independently",
    },
  ];

  const orgRows: DetailRow[] = [
    {
      label: "Führungszeugnis vorgelegt am",
      value: formatDate(member.good_conduct_certificate_presented_date),
      edit: text("good_conduct_certificate_presented_date", "date"),
      field: "good_conduct_certificate_presented_date",
    },
    ...hidden.when<DetailRow>("member", "good_conduct_certificate_presented_date", {
      label: "Führungszeugnis gültig",
      value: boolBadge(member.good_conduct_certificate_valid),
    }),
    {
      label: "Schlüssel",
      value: boolBadge(member.has_key),
      edit: check("has_key"),
      field: "has_key",
    },
    {
      label: "Freikarte Halle",
      value: boolBadge(member.has_free_ticket_gym),
      edit: check("has_free_ticket_gym"),
      field: "has_free_ticket_gym",
    },
    {
      // A guest: the number need not be the section's, and the office is not asked.
      label: "DAV-Mitglied einer anderen Sektion",
      value: boolBadge(member.dav_other_section),
      edit: check("dav_other_section"),
      field: "dav_other_section",
    },
  ];

  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault();
        setFieldErrors({});
        setSaving(true);
        const body: MemberUpdate = {
          prename: form.prename,
          lastname: form.lastname,
          email: form.email,
          alternative_email: form.alternative_email || null,
          phone_number: form.phone_number,
          birth_date: form.birth_date || null,
          gender: form.gender === "" ? null : Number(form.gender),
          join_date: form.join_date || null,
          leave_date: form.leave_date || null,
          comments: form.comments,
          legal_guardians: form.legal_guardians,
          active: form.active,
          street: form.street,
          plz: form.plz,
          town: form.town,
          address_extra: form.address_extra,
          country: form.country,
          iban: form.iban || null,
          swimming_badge: form.swimming_badge,
          climbing_badge: form.climbing_badge,
          alpine_experience: form.alpine_experience,
          dav_badge_no: davBadgeNoToSave(member, form.dav_badge_no, davNumberPrefix),
          ticket_no: form.ticket_no,
          allergies: form.allergies,
          tetanus_vaccination: form.tetanus_vaccination,
          medication: form.medication,
          photos_may_be_taken: form.photos_may_be_taken,
          may_cancel_appointment_independently:
            form.may_cancel === "" ? null : form.may_cancel === "true",
        };
        if (mayChangeOrganizationals) {
          body.good_conduct_certificate_presented_date =
            form.good_conduct_certificate_presented_date || null;
          body.has_key = form.has_key;
          body.has_free_ticket_gym = form.has_free_ticket_gym;
          body.dav_other_section = form.dav_other_section;
        }
        // The login-account link is permission-gated server-side
        // (may_set_auth_user), so it only travels when it actually changed —
        // otherwise every save by a user without that permission would 403.
        // The groups are gated the same way (may_change_member_group).
        const groupsBefore = member.groups.map((g) => g.id).sort((a, b) => a - b);
        const groupsAfter = [...form.group_ids].sort((a, b) => a - b);
        if (groupsAfter.join(",") !== groupsBefore.join(",")) {
          body.group_ids = form.group_ids;
        }
        if (form.user_id !== String(member.user_id ?? "")) {
          body.user_id = form.user_id === "" ? null : Number(form.user_id);
        }
        try {
          // Hidden fields stay as they are.
          await mutation.mutateAsync(hidden.omit(body, "member"));
          await runFlushes();
          toast.success("Gespeichert.");
          setEditing(false);
        } catch (err) {
          if (err instanceof ApiError) setFieldErrors(err.fieldErrors);
          // mutateAsync/runFlushes only ever reject with an Error subclass.
          toast.error((err as Error).message);
        } finally {
          setSaving(false);
        }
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
              <Button type="submit" busy={saving}>
                Speichern
              </Button>
            </Fragment>
          ) : (
            <Fragment key="view">
              <Button type="button" variant="ghost" onClick={() => history.back()}>
                Zurück
              </Button>
              <MemberActions member={member} />
              {allows(member, "delete") && (
                <Button
                  type="button"
                  variant="danger"
                  busy={removeMutation.isPending}
                  onClick={async () => {
                    if (
                      await confirm({
                        message: `„${member.name}“ wirklich löschen?`,
                        danger: true,
                        confirmLabel: "Löschen",
                      })
                    )
                      removeMutation.mutate(undefined);
                  }}
                >
                  Löschen
                </Button>
              )}
              {allows(member, "change") && (
                <Button type="button" onClick={startEditing}>
                  Bearbeiten
                </Button>
              )}
            </Fragment>
          )
        }
      />
      <Tabs
        tabs={[
          {
            id: "stammdaten",
            label: "Stammdaten",
            content: (
              <EditableDetail
                rows={withHints(hidden.rows(mainRows, "member"), "member")}
                editing={editing}
                errors={fieldErrors}
              />
            ),
          },
          // A tab whose every field is hidden is left out.
          ...(hidden.rows(contactRows, "member").length
            ? [
                {
                  id: "kontakt",
                  label: "Kontaktdaten",
                  content: (
                    <EditableDetail
                      rows={withHints(hidden.rows(contactRows, "member"), "member")}
                      editing={editing}
                      errors={fieldErrors}
                    />
                  ),
                },
              ]
            : []),
          // Never empty: the activities are no field of their own.
          {
            id: "skills",
            label: "Fähigkeiten",
            content: (
              <EditableDetail
                rows={withHints(hidden.rows(skillsRows, "member"), "member")}
                editing={editing}
                errors={fieldErrors}
              />
            ),
          },
          // A tab whose every field is hidden is left out.
          ...(hidden.rows(othersRows, "member").length
            ? [
                {
                  id: "sonstiges",
                  label: "Sonstiges",
                  content: (
                    <EditableDetail
                      rows={withHints(hidden.rows(othersRows, "member"), "member")}
                      editing={editing}
                      errors={fieldErrors}
                    />
                  ),
                },
              ]
            : []),
          ...(mayChangeOrganizationals && hidden.rows(orgRows, "member").length
            ? [
                {
                  id: "org",
                  label: "Organisatorisch",
                  content: (
                    <EditableDetail
                      rows={withHints(hidden.rows(orgRows, "member"), "member")}
                      editing={editing}
                      errors={fieldErrors}
                    />
                  ),
                },
              ]
            : []),
          {
            id: "notfall",
            label: "Notfallkontakte",
            content: (
              <>
                {sectionNote("emergency-contacts")}
                <EmergencyContactsInline
                  memberId={member.id}
                  editing={editing}
                  registerFlush={getRegistrar("notfall")}
                />
              </>
            ),
          },
          {
            id: "dokumente",
            label: "Dokumente",
            content: (
              <>
                {sectionNote("documents")}
                <DocumentsInline
                  memberId={member.id}
                  editing={editing}
                  registerFlush={getRegistrar("dokumente")}
                />
              </>
            ),
          },
          {
            id: "ausbildungen",
            label: "Ausbildungen",
            content: (
              <>
                {sectionNote("trainings")}
                <TrainingsInline
                  memberId={member.id}
                  editing={editing}
                  registerFlush={getRegistrar("trainings")}
                />
              </>
            ),
          },
          // The access list grants rights over other members, so like the admin
          // it needs the PermissionMember model permissions on top of being able
          // to change this member.
          ...(canAny("members.view_permissionmember", "members.change_permissionmember")
            ? [
                {
                  id: "berechtigungen",
                  label: "Berechtigungen",
                  content: (
                    <PermissionMembersInline
                      memberId={member.id}
                      editing={editing}
                      registerFlush={getRegistrar("berechtigungen")}
                    />
                  ),
                },
              ]
            : []),
          // The history endpoint's own rule (`view_history`): whoever may
          // change the object, and auditors.
          ...(allows(member, "view_history")
            ? [
                {
                  id: "verlauf",
                  label: "Verlauf",
                  content: <AuditHistoryTab model="members.member" objectId={member.id} />,
                },
              ]
            : []),
        ]}
      />
    </form>
  );
}

/* --- inline: Notfallkontakte (staged edit/add/delete, flushed on Save) ---- */

type EmergencyDraft = { prename: string; lastname: string; email: string; phone_number: string };
const emptyEmergency: EmergencyDraft = { prename: "", lastname: "", email: "", phone_number: "" };

function EmergencyContactsInline({
  memberId,
  editing,
  registerFlush,
}: {
  memberId: number;
  editing: boolean;
  registerFlush: (fn: () => Promise<void>) => void;
}) {
  const listKey = queryKeys.memberEmergencyContacts(memberId);
  const query = useApiQuery<EmergencyContactOut[]>(listKey, () => fetchEmergencyContacts(memberId));
  const createM = useApiMutation<EmergencyContactOut, EmergencyContactCreate>(
    (body) =>
      unwrap(
        client.POST("/api/members/{member_id}/emergency-contacts", {
          params: { path: { member_id: memberId } },
          body,
        }),
      ),
    { invalidate: [listKey, ["members", memberId]] },
  );
  const updateM = useApiMutation<EmergencyContactOut, { id: number; body: EmergencyContactUpdate }>(
    ({ id, body }) =>
      unwrap(
        client.PATCH("/api/members/emergency-contacts/{contact_id}", {
          params: { path: { contact_id: id } },
          body,
        }),
      ),
    { invalidate: [listKey, ["members", memberId]] },
  );
  const delM = useApiMutation<unknown, number>(
    (id) =>
      unwrap(
        client.DELETE("/api/members/emergency-contacts/{contact_id}", {
          params: { path: { contact_id: id } },
        }),
      ),
    { invalidate: [listKey, ["members", memberId]] },
  );

  const serverRows = (query.data ?? []).map((r) => ({
    id: r.id,
    data: {
      prename: r.prename,
      lastname: r.lastname,
      email: r.email ?? "",
      phone_number: r.phone_number,
    } as EmergencyDraft,
  }));

  const { rows, setRow, removeRow, addRow } = useInlineDraft<EmergencyDraft>({
    serverRows,
    editing,
    create: (d) => createM.mutateAsync(d),
    update: (id, d) => updateM.mutateAsync({ id, body: d }),
    remove: (id) => delM.mutateAsync(id),
    registerFlush,
  });

  const [adding, setAdding] = useState<EmergencyDraft | null>(null);

  const field = (row: DraftRow<EmergencyDraft>, key: keyof EmergencyDraft, type = "text") =>
    editing ? (
      <input
        type={type}
        value={row.data[key]}
        onChange={(e) => setRow(row, { ...row.data, [key]: e.target.value })}
      />
    ) : (
      row.data[key] || "—"
    );

  return (
    <>
      <InlineTable
        title="Notfallkontakte"
        rows={rows}
        rowKey={(row) => row.key}
        editing={editing}
        onDelete={(row) => removeRow(row)}
        onAdd={() => setAdding({ ...emptyEmergency })}
        addLabel="Notfallkontakt"
        columns={[
          { header: "Vorname", cell: (row) => field(row, "prename") },
          { header: "Nachname", cell: (row) => field(row, "lastname") },
          { header: "E-Mail", cell: (row) => field(row, "email", "email") },
          { header: "Telefonnummer (mobil)", cell: (row) => field(row, "phone_number") },
        ]}
      />
      {adding && (
        <Modal title="Notfallkontakt hinzufügen" onClose={() => setAdding(null)} size="sm">
          <div className="stack">
            <Field label="Vorname *">
              <input
                value={adding.prename}
                onChange={(e) => setAdding({ ...adding, prename: e.target.value })}
              />
            </Field>
            <Field label="Nachname *">
              <input
                value={adding.lastname}
                onChange={(e) => setAdding({ ...adding, lastname: e.target.value })}
              />
            </Field>
            <Field label="E-Mail">
              <input
                type="email"
                value={adding.email}
                onChange={(e) => setAdding({ ...adding, email: e.target.value })}
              />
            </Field>
            <Field label="Telefonnummer (mobil) *">
              <input
                value={adding.phone_number}
                onChange={(e) => setAdding({ ...adding, phone_number: e.target.value })}
              />
            </Field>
            <div className="row-actions">
              <Button
                type="button"
                disabled={
                  !adding.prename.trim() || !adding.lastname.trim() || !adding.phone_number.trim()
                }
                onClick={() => {
                  addRow(adding);
                  setAdding(null);
                }}
              >
                Hinzufügen
              </Button>
              <Button type="button" variant="ghost" onClick={() => setAdding(null)}>
                Abbrechen
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}

/* --- inline: Dokumente (add multipart + delete) -------------------------- */

async function postMemberDocument(memberId: number, form: FormData): Promise<MemberDocumentOut> {
  const token = getToken();
  const res = await apiFetch(`${API_BASE}/api/members/${memberId}/documents`, {
    method: "POST",
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    body: form,
  });
  if (!res.ok) {
    let detail: unknown = undefined;
    try {
      detail = await res.json();
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as MemberDocumentOut;
}

function documentHref(url: string): string {
  return url.startsWith("http") ? url : `${API_BASE}${url}`;
}

/** A document row: existing rows carry a filename + url; a staged new row carries
 *  the File to upload on Save (uploaded, not editable, in place). */
type DocumentDraft = { filename: string; file: File | null; file_url: string | null };

function DocumentsInline({
  memberId,
  editing,
  registerFlush,
}: {
  memberId: number;
  editing: boolean;
  registerFlush: (fn: () => Promise<void>) => void;
}) {
  const listKey = queryKeys.memberDocuments(memberId);
  const query = useApiQuery<MemberDocumentOut[]>(listKey, () => fetchMemberDocuments(memberId));
  const createM = useApiMutation<MemberDocumentOut, File>(
    (f) => {
      const fd = new FormData();
      fd.append("f", f);
      return postMemberDocument(memberId, fd);
    },
    { invalidate: [listKey] },
  );
  const delM = useApiMutation<unknown, number>(
    (id) =>
      unwrap(
        client.DELETE("/api/members/member-documents/{document_id}", {
          params: { path: { document_id: id } },
        }),
      ),
    { invalidate: [listKey] },
  );

  const serverRows = (query.data ?? []).map((r) => ({
    id: r.id,
    data: { filename: r.filename, file: null, file_url: r.file_url ?? null } as DocumentDraft,
  }));

  const { rows, removeRow, addRow } = useInlineDraft<DocumentDraft>({
    serverRows,
    editing,
    // Documents are not editable in place, so only create (upload) / delete run.
    // A pending row always carries a file: it is only ever staged below once one
    // has been chosen (the "Hinzufügen" button stays disabled until then).
    create: (d) => createM.mutateAsync(d.file as File),
    /* v8 ignore next -- unreachable: this inline never calls setRow, so
     * useInlineDraft's flush never has an edited row to pass to `update`. */
    update: () => Promise.resolve(),
    remove: (id) => delM.mutateAsync(id),
    registerFlush,
  });

  const [adding, setAdding] = useState(false);
  const [file, setFile] = useState<File | null>(null);

  return (
    <>
      <InlineTable
        title="Dokumente"
        rows={rows}
        rowKey={(row) => row.key}
        editing={editing}
        onDelete={(row) => removeRow(row)}
        onAdd={() => {
          setFile(null);
          setAdding(true);
        }}
        addLabel="Dokument"
        columns={[
          {
            header: "Datei",
            cell: (row) =>
              row.data.file_url ? (
                <a href={documentHref(row.data.file_url)} target="_blank" rel="noreferrer">
                  {row.data.filename}
                </a>
              ) : (
                <span>
                  {row.data.filename} <span className="muted small">(neu)</span>
                </span>
              ),
          },
        ]}
      />
      {adding && (
        <Modal title="Dokument hinzufügen" onClose={() => setAdding(false)} size="sm">
          <div className="stack">
            <Field label="Datei" hint="PDF oder Bild, maximal 5 MiB.">
              <input
                type="file"
                accept="application/pdf,image/jpeg,image/png,image/gif"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
            </Field>
            <div className="row-actions">
              <Button
                type="button"
                disabled={!file}
                onClick={() => {
                  // `disabled` above already guarantees a file is chosen.
                  addRow({ filename: file!.name, file, file_url: null });
                  setAdding(false);
                }}
              >
                Hinzufügen
              </Button>
              <Button type="button" variant="ghost" onClick={() => setAdding(false)}>
                Abbrechen
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}

/* --- inline: Ausbildungen -------------------------------------------------
 * Edit-in-place for the straightforward fields (title, date, participated,
 * passed) plus add / remove, all flushed on the main Save — matching the
 * admin's ``TrainingOnMemberInline`` (which had ``extra = 1``). The activities
 * of a training are still edited on its own detail page (the title links there);
 * the certificate of attendance is uploaded from the row. */

type TrainingData = {
  title: string;
  date: string;
  participated: boolean;
  passed: boolean;
  category_name: string;
  category_id: number | null;
  certificate: string | null;
};

function TrainingsInline({
  memberId,
  editing,
  registerFlush,
}: {
  memberId: number;
  editing: boolean;
  registerFlush: (fn: () => Promise<void>) => void;
}) {
  const query = useApiQuery<TrainingBrief[]>(queryKeys.memberTrainings(memberId), () =>
    fetchMemberTrainings(memberId),
  );
  // Participated / passed need manage_success_trainings (the admin inline's
  // field_change_permissions) or the global add/change permission (the
  // standalone training admin has no field restrictions); the API refuses them
  // otherwise.
  const { can } = usePermissions();
  const mayManage = can("members.manage_success_trainings");
  const maySetSuccessOnCreate = mayManage || can("members.add_global_membertraining");
  const maySetSuccessOnUpdate = mayManage || can("members.change_global_membertraining");
  const maySetSuccess = (row: { id: number | null }) =>
    row.id === null ? maySetSuccessOnCreate : maySetSuccessOnUpdate;
  const updateM = useApiMutation<TrainingOut, { id: number; body: MemberTrainingUpdate }>(
    ({ id, body }) =>
      unwrap(
        client.PATCH("/api/members/trainings/{training_id}", {
          params: { path: { training_id: id } },
          body,
        }),
      ),
    { invalidate: [queryKeys.trainings()] },
  );
  const createM = useApiMutation<TrainingOut, TrainingData>(
    (d) =>
      unwrap(
        client.POST("/api/members/trainings", {
          body: {
            member_id: memberId,
            category_id: d.category_id as number,
            title: d.title,
            date: d.date || null,
            activity_ids: [],
            ...(maySetSuccessOnCreate && { participated: d.participated, passed: d.passed }),
          },
        }),
      ),
    { invalidate: [queryKeys.trainings()] },
  );
  const removeM = useApiMutation<unknown, number>(
    (id) =>
      unwrap(
        client.DELETE("/api/members/trainings/{training_id}", {
          params: { path: { training_id: id } },
        }),
      ),
    { invalidate: [queryKeys.trainings()] },
  );
  const categories = useTrainingCategories();
  const [adding, setAdding] = useState<TrainingData | null>(null);

  const serverRows = (query.data ?? []).map((t) => ({
    id: t.id,
    data: {
      title: t.title ?? "",
      date: t.date ?? "",
      participated: t.participated ?? false,
      passed: t.passed ?? false,
      category_name: t.category_name,
      category_id: t.category_id ?? null,
      certificate: t.certificate ?? null,
    } as TrainingData,
  }));

  const { rows, setRow, removeRow, addRow } = useInlineDraft<TrainingData>({
    serverRows,
    editing,
    create: (d) => createM.mutateAsync(d),
    update: (id, d) =>
      updateM.mutateAsync({
        id,
        body: {
          title: d.title,
          date: d.date || null,
          ...(maySetSuccessOnUpdate && { participated: d.participated, passed: d.passed }),
        },
      }),
    remove: (id) => removeM.mutateAsync(id),
    registerFlush,
  });

  const categoryOptions = (categories.data ?? []).map((c) => ({ value: c.id, label: c.name }));

  return (
    <>
      <InlineTable
        title="Ausbildungen"
        rows={rows}
        rowKey={(row) => row.key}
        editing={editing}
        empty="Keine Ausbildungen."
        onDelete={(row) => removeRow(row)}
        onAdd={
          categoryOptions.length
            ? () =>
                setAdding({
                  title: "",
                  date: "",
                  participated: false,
                  passed: false,
                  category_name: categoryOptions[0].label,
                  category_id: categoryOptions[0].value,
                  certificate: null,
                })
            : undefined
        }
        addLabel="Ausbildung"
        columns={[
          { header: "Kategorie", cell: (row) => row.data.category_name },
          {
            header: "Titel",
            cell: (row) =>
              editing ? (
                <input
                  value={row.data.title}
                  onChange={(e) => setRow(row, { ...row.data, title: e.target.value })}
                />
              ) : (
                <Link to={`/kompass/trainings/${row.id}`}>{row.data.title || "—"}</Link>
              ),
          },
          {
            header: "Datum",
            cell: (row) =>
              editing ? (
                <input
                  type="date"
                  value={row.data.date}
                  onChange={(e) => setRow(row, { ...row.data, date: e.target.value })}
                />
              ) : (
                formatDate(row.data.date)
              ),
          },
          {
            header: "Teilgenommen",
            cell: (row) =>
              editing && maySetSuccess(row) ? (
                <input
                  type="checkbox"
                  checked={row.data.participated}
                  onChange={(e) => setRow(row, { ...row.data, participated: e.target.checked })}
                />
              ) : (
                boolBadge(row.data.participated)
              ),
          },
          {
            header: "Bestanden",
            cell: (row) =>
              editing && maySetSuccess(row) ? (
                <input
                  type="checkbox"
                  checked={row.data.passed}
                  onChange={(e) => setRow(row, { ...row.data, passed: e.target.checked })}
                />
              ) : (
                boolBadge(row.data.passed)
              ),
          },
          {
            header: "Nachweis",
            cell: (row) =>
              row.id === null ? (
                <span className="muted small">nach dem Speichern</span>
              ) : (
                <TrainingCertificate
                  trainingId={row.id}
                  url={row.data.certificate}
                  editing={editing}
                />
              ),
          },
        ]}
      />
      {adding && (
        <Modal title="Ausbildung hinzufügen" onClose={() => setAdding(null)} size="sm">
          <div className="stack">
            <Field label="Kategorie *">
              <Select
                // Always seeded from categoryOptions[0] above, and onChange only
                // ever receives a value Select was itself given as an option.
                value={String(adding.category_id)}
                onChange={(v) => {
                  const opt = categoryOptions.find((o) => String(o.value) === v)!;
                  setAdding({ ...adding, category_id: Number(v), category_name: opt.label });
                }}
                options={categoryOptions}
              />
            </Field>
            <Field label="Titel *">
              <input
                value={adding.title}
                onChange={(e) => setAdding({ ...adding, title: e.target.value })}
              />
            </Field>
            <Field label="Datum">
              <input
                type="date"
                value={adding.date}
                onChange={(e) => setAdding({ ...adding, date: e.target.value })}
              />
            </Field>
            <div className="row-actions">
              <Button
                type="button"
                disabled={!adding.title.trim() || !adding.category_id}
                onClick={() => {
                  addRow(adding);
                  setAdding(null);
                }}
              >
                Hinzufügen
              </Button>
              <Button type="button" variant="ghost" onClick={() => setAdding(null)}>
                Abbrechen
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}

/** Upload / open a training's certificate of attendance (multipart). */
function TrainingCertificate({
  trainingId,
  url,
  editing,
}: {
  trainingId: number;
  url: string | null;
  editing: boolean;
}) {
  const toast = useToast();
  const upload = useApiMutation(
    async (f: File) => {
      const fd = new FormData();
      fd.append("f", f);
      const res = await apiFetch(`${API_BASE}/api/members/trainings/${trainingId}/certificate`, {
        method: "POST",
        headers: { Authorization: `Bearer ${getToken()}` },
        body: fd,
      });
      if (!res.ok) {
        let detail: unknown = null;
        try {
          detail = await res.json();
        } catch {
          /* non-JSON error body */
        }
        throw new ApiError(res.status, detail);
      }
      return res.json();
    },
    {
      invalidate: [queryKeys.trainings()],
      onSuccess: () => toast.success("Nachweis hochgeladen."),
      onError: (e: Error) => toast.error(e.message),
    },
  );

  if (!editing) {
    return url ? (
      <a href={documentHref(url)} target="_blank" rel="noreferrer">
        Öffnen
      </a>
    ) : (
      <span className="muted">—</span>
    );
  }
  return (
    <div className="stack">
      {url && (
        <a href={documentHref(url)} target="_blank" rel="noreferrer">
          Aktuellen Nachweis öffnen
        </a>
      )}
      <input
        type="file"
        accept="application/pdf,image/jpeg,image/png,image/gif"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) upload.mutate(f);
        }}
      />
    </div>
  );
}

/* --- inline: Berechtigungen (PermissionMember ACL, SENSITIVE) ------------ */

type PermData = {
  list_member_ids: number[];
  view_member_ids: number[];
  change_member_ids: number[];
  delete_member_ids: number[];
  list_group_ids: number[];
  view_group_ids: number[];
  change_group_ids: number[];
  delete_group_ids: number[];
};

const emptyPerm: PermData = {
  list_member_ids: [],
  view_member_ids: [],
  change_member_ids: [],
  delete_member_ids: [],
  list_group_ids: [],
  view_group_ids: [],
  change_group_ids: [],
  delete_group_ids: [],
};

const PERM_ROWS = [
  { label: "Auflisten", mk: "list_member_ids", gk: "list_group_ids" },
  { label: "Ansehen", mk: "view_member_ids", gk: "view_group_ids" },
  { label: "Ändern", mk: "change_member_ids", gk: "change_group_ids" },
  { label: "Löschen", mk: "delete_member_ids", gk: "delete_group_ids" },
] as const;

function PermissionMembersInline({
  memberId,
  editing,
  registerFlush,
}: {
  memberId: number;
  editing: boolean;
  registerFlush: (fn: () => Promise<void>) => void;
}) {
  const listKey = queryKeys.memberPermissions(memberId);
  const query = useApiQuery<MemberPermissionOut[]>(listKey, () => fetchPermissionMembers(memberId));
  const { can } = usePermissions();
  const canAdd = can("members.add_permissionmember");
  const canChange = can("members.change_permissionmember");
  const canDelete = can("members.delete_permissionmember");

  const optionsEnabled = editing || (query.data?.length ?? 0) > 0;
  const membersQuery = useMembers({ enabled: optionsEnabled });
  const groupsQuery = useGroups({ enabled: optionsEnabled });
  const memberOpts = membersQuery.data ?? [];
  const groupOpts = groupsQuery.data ?? [];
  const memberName = (id: number) => memberOpts.find((m) => m.id === id)?.name ?? `#${id}`;
  const groupName = (id: number) => groupOpts.find((g) => g.id === id)?.name ?? `#${id}`;

  const createM = useApiMutation<MemberPermissionOut, MemberPermissionIn>(
    (body) =>
      unwrap(
        client.POST("/api/members/{member_id}/permission-members", {
          params: { path: { member_id: memberId } },
          body,
        }),
      ),
    { invalidate: [listKey], markStale: [queryKeys.members(), queryKeys.excursions()] },
  );
  const updateM = useApiMutation<MemberPermissionOut, { id: number; body: MemberPermissionIn }>(
    ({ id, body }) =>
      unwrap(
        client.PATCH("/api/members/permission-members/{permission_id}", {
          params: { path: { permission_id: id } },
          body,
        }),
      ),
    { invalidate: [listKey], markStale: [queryKeys.members(), queryKeys.excursions()] },
  );
  const delM = useApiMutation<unknown, number>(
    (id) =>
      unwrap(
        client.DELETE("/api/members/permission-members/{permission_id}", {
          params: { path: { permission_id: id } },
        }),
      ),
    { invalidate: [listKey], markStale: [queryKeys.members(), queryKeys.excursions()] },
  );

  const serverRows = (query.data ?? []).map((r) => ({
    id: r.id,
    data: {
      list_member_ids: r.list_member_ids ?? [],
      view_member_ids: r.view_member_ids ?? [],
      change_member_ids: r.change_member_ids ?? [],
      delete_member_ids: r.delete_member_ids ?? [],
      list_group_ids: r.list_group_ids ?? [],
      view_group_ids: r.view_group_ids ?? [],
      change_group_ids: r.change_group_ids ?? [],
      delete_group_ids: r.delete_group_ids ?? [],
    } as PermData,
  }));

  const { rows, setRow, removeRow, addRow } = useInlineDraft<PermData>({
    serverRows,
    editing,
    create: (d) => createM.mutateAsync(d),
    update: (id, d) => updateM.mutateAsync({ id, body: d }),
    remove: (id) => delM.mutateAsync(id),
    registerFlush,
  });

  const memberSelect = (values: number[], onChange: (v: number[]) => void) => (
    <MultiSelect
      options={memberOpts.map((m) => ({ value: m.id, label: m.name }))}
      selected={values}
      onChange={onChange}
      placeholder="Teilnehmende"
    />
  );
  const groupSelect = (values: number[], onChange: (v: number[]) => void) => (
    <MultiSelect
      options={groupOpts.map((g) => ({ value: g.id, label: g.name }))}
      selected={values}
      onChange={onChange}
      placeholder="Gruppe"
    />
  );

  return (
    <InlineTable
      title="Berechtigungen"
      rows={rows}
      rowKey={(row) => row.key}
      editing={editing}
      onDelete={canDelete ? (row) => removeRow(row) : undefined}
      onAdd={canAdd ? () => addRow({ ...emptyPerm }) : undefined}
      addLabel="Berechtigungssatz"
      empty="Keine Berechtigungen."
      columns={PERM_ROWS.map((p) => ({
        header: p.label,
        cell: (row: DraftRow<PermData>) =>
          editing && (row.id === null ? canAdd : canChange) ? (
            <div className="stack">
              {memberSelect(row.data[p.mk], (v) =>
                setRow(row, { ...row.data, [p.mk]: v } as PermData),
              )}
              {groupSelect(row.data[p.gk], (v) =>
                setRow(row, { ...row.data, [p.gk]: v } as PermData),
              )}
            </div>
          ) : (
            <div className="small">
              <div>
                Teilnehmende:{" "}
                {row.data[p.mk].length ? row.data[p.mk].map(memberName).join(", ") : "—"}
              </div>
              <div>
                Gruppen: {row.data[p.gk].length ? row.data[p.gk].map(groupName).join(", ") : "—"}
              </div>
            </div>
          ),
      }))}
    />
  );
}

/** Workflow-action buttons that POST to the members action endpoints. */
function MemberActions({ member }: { member: MemberOut }) {
  const toast = useToast();
  const navigate = useNavigate();
  const confirm = useConfirmDialog();

  const recipient = member.email || member.name;

  const action = (
    flag: keyof MemberOut["permissions"],
    label: string,
    question: string,
    success: string,
    run: () => Promise<unknown>,
  ) => ({ flag, label, question, success, run });

  // Each of these sends an e-mail immediately, so each asks first and then says
  // what was sent and to whom.
  const actions = [
    action(
      "request_echo",
      "Echo anfordern",
      `${member.name} per E-Mail an ${recipient} auffordern, die eigenen Daten zu prüfen?`,
      `Rückmeldungs-Anfrage an ${recipient} verschickt.`,
      () =>
        unwrap(
          client.POST("/api/members/{member_id}/request-echo", {
            params: { path: { member_id: member.id } },
          }),
        ),
    ),
    action(
      "invite_as_user",
      "Als Nutzer*in einladen",
      `${member.name} per E-Mail an ${recipient} einladen, einen Kompass-Zugang anzulegen?`,
      `Einladung an ${recipient} verschickt.`,
      () =>
        unwrap(
          client.POST("/api/members/{member_id}/invite-as-user", {
            params: { path: { member_id: member.id } },
          }),
        ),
    ),
    action(
      "request_password_reset",
      "Passwort-Reset anfordern",
      `${member.name} per E-Mail an ${recipient} einen Link zum Zurücksetzen des Passworts schicken?`,
      `Passwort-Link an ${recipient} verschickt.`,
      () =>
        unwrap(
          client.POST("/api/members/{member_id}/request-password-reset", {
            params: { path: { member_id: member.id } },
          }),
        ),
    ),
    action(
      "request_registration_form",
      "Anmeldebogen anfordern",
      `${member.name} per E-Mail an ${recipient} auffordern, den unterschriebenen Anmeldebogen hochzuladen?`,
      `Anfrage an ${recipient} verschickt.`,
      () =>
        unwrap(
          client.POST("/api/members/{member_id}/request-registration-form", {
            params: { path: { member_id: member.id } },
          }),
        ),
    ),
    // Offered as the member's `permissions` allow them.
  ].filter((a) => allows(member, a.flag));
  const mayUnconfirm = allows(member, "unconfirm");
  // What the office's link does, for the holders of `confirm_dav_membership`
  // and never on one's own membership (the flag says both); taking it back
  // does not ask the office again.
  const davConfirmed = Boolean(member.dav_badge_confirmed_date);
  const mayConfirmDav = Boolean(member.dav_badge_no) && allows(member, "confirm_dav_membership");

  const mutation = useApiMutation((a: (typeof actions)[number]) => a.run(), {
    invalidate: [["members"], ["members", member.id]],
    onSuccess: (_data, a) => toast.success(a.success),
    onError: (e: Error) => toast.error(e.message),
  });

  // Unconfirming turns the member back into an unconfirmed registration, so it
  // needs a confirmation and then navigates to where the record now lives —
  // staying on this page would 404 (the member-only endpoint no longer resolves).
  const unconfirmMutation = useApiMutation<unknown, void>(
    () =>
      unwrap(
        client.POST("/api/members/{member_id}/unconfirm", {
          params: { path: { member_id: member.id } },
        }),
      ),
    {
      invalidate: [["members"], ["members", member.id], ["registrations"]],
      onSuccess: () => {
        toast.success("Bestätigung aufgehoben.");
        navigate("/kompass/registrations");
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const davMutation = useApiMutation<unknown, void>(
    () => {
      const params = { params: { path: { member_id: member.id } } };
      return unwrap(
        davConfirmed
          ? client.DELETE("/api/members/{member_id}/dav-confirmation", params)
          : client.POST("/api/members/{member_id}/dav-confirmation", params),
      );
    },
    {
      invalidate: [["members"], ["members", member.id]],
      onSuccess: () =>
        toast.success(
          davConfirmed
            ? "Bestätigung der DAV-Mitgliedschaft zurückgenommen."
            : "DAV-Mitgliedschaft bestätigt.",
        ),
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const busy = mutation.isPending || unconfirmMutation.isPending || davMutation.isPending;

  if (actions.length === 0 && !mayUnconfirm && !mayConfirmDav) return null;
  return (
    <Menu label="Aktionen">
      {actions.map((a) => (
        <Button
          key={a.label}
          type="button"
          variant="ghost"
          busy={busy}
          onClick={async () => {
            if (await confirm({ title: a.label, message: a.question, confirmLabel: "Senden" }))
              mutation.mutate(a);
          }}
        >
          {a.label}
        </Button>
      ))}
      {mayConfirmDav && (
        <Button
          type="button"
          variant="ghost"
          busy={busy}
          onClick={async () => {
            const label = davConfirmed
              ? "DAV-Bestätigung zurücknehmen"
              : "DAV-Mitgliedschaft bestätigen";
            const message = davConfirmed
              ? `Die Bestätigung der DAV-Mitgliedsnummer ${member.dav_badge_no} von ${member.name} zurücknehmen?`
              : `Bestätigen, dass ${member.name} mit der Nummer ${member.dav_badge_no} Mitglied der Sektion ist?`;
            if (await confirm({ title: label, message, confirmLabel: "Ja" })) davMutation.mutate();
          }}
        >
          {davConfirmed ? "DAV-Bestätigung zurücknehmen" : "DAV-Mitgliedschaft bestätigen"}
        </Button>
      )}
      {mayUnconfirm && (
        <Button
          type="button"
          variant="danger"
          busy={busy}
          onClick={async () => {
            if (
              await confirm({
                title: "Bestätigung aufheben",
                message: `Die Bestätigung von ${member.name} aufheben? Der Eintrag wird wieder zu einer offenen Registrierung.`,
                confirmLabel: "Aufheben",
                danger: true,
              })
            )
              unconfirmMutation.mutate();
          }}
        >
          Bestätigung aufheben
        </Button>
      )}
    </Menu>
  );
}

/* --- route fragment ------------------------------------------------------ */
export const membersRoutes = (
  <>
    <Route path="meine/gruppen" element={<MeineGruppen />} />
    <Route path="members" element={<MembersList />} />
    <Route path="members/:id" element={<MemberDetailPage />} />
    <Route path="groups/:groupId/members" element={<MembersOfGroup />} />
    <Route path="registrations" element={<RegistrationsList />} />
    <Route path="registrations/:id" element={<RegistrationDetailPage />} />
    <Route path="waiters" element={<WaitersList />} />
    <Route path="waiters/:id" element={<WaiterDetailPage />} />
    <Route path="trainings" element={<TrainingsList />} />
    <Route path="trainings/:id" element={<TrainingDetailPage />} />
    <Route path="youth-leader-search" element={<YouthLeaderSearch />} />
  </>
);
