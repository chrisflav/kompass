import { useState } from "react";

import { ApiError, client, unwrap } from "../../api/http";
import { usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import {
  Badge,
  Button,
  DataTable,
  Field,
  Modal,
  QueryBoundary,
  useConfirmDialog,
  useToast,
} from "../../components/ui";
import type { components } from "../../api/schema";

export type ExcursionOption = components["schemas"]["ExcursionOptionOut"];

/**
 * The selection lists an excursion is described with, following the DAV
 * website (Kurs, Tour, Veranstaltung). Each section fills them with its own
 * entries; they are tabs of the Kategorien page next to the categories.
 */
export const EXCURSION_OPTION_LISTS = [
  { kind: "course_level", label: "Kursstufen" },
  { kind: "technique", label: "Technik" },
  { kind: "fitness", label: "Kondition" },
  { kind: "season", label: "Saison/Programm" },
  { kind: "event_type", label: "Eventarten" },
  { kind: "venue", label: "Orte" },
] as const;

export type ExcursionOptionKind = (typeof EXCURSION_OPTION_LISTS)[number]["kind"];

export function isExcursionOptionKind(value: string | null): value is ExcursionOptionKind {
  return EXCURSION_OPTION_LISTS.some((l) => l.kind === value);
}

export function excursionOptionList(kind: ExcursionOptionKind) {
  return EXCURSION_OPTION_LISTS.find((l) => l.kind === kind)!;
}

const KEY = ["excursion-options"];

/** How a venue's place reads: postcode and place, as on the excursion. */
export function venuePlace(o: { place?: string | null; postcode?: string | null }) {
  return [o.postcode, o.place].filter(Boolean).join(" ");
}

/** PLZ and Ort of a venue; an excursion held there takes them over. */
function PlaceFields({
  place,
  postcode,
  onPlace,
  onPostcode,
}: {
  place: string;
  postcode: string;
  onPlace: (v: string) => void;
  onPostcode: (v: string) => void;
}) {
  return (
    <div className="plz-ort">
      <Field label="PLZ">
        <input value={postcode} onChange={(e) => onPostcode(e.target.value)} maxLength={30} />
      </Field>
      <Field label="Ort">
        <input value={place} onChange={(e) => onPlace(e.target.value)} maxLength={50} />
      </Field>
    </div>
  );
}

/** All six lists in one request; each tab shows its own slice. */
export function useExcursionOptions(enabled: boolean) {
  return useApiQuery(KEY, () => unwrap(client.GET("/api/members/excursion-options")), {
    enabled,
  });
}

export function ExcursionOptionTable({
  kind,
  query,
}: {
  kind: ExcursionOptionKind;
  query: ReturnType<typeof useExcursionOptions>;
}) {
  const { can } = usePermissions();
  const toast = useToast();
  const [editing, setEditing] = useState<ExcursionOption | null>(null);
  const mayChange = can("members.change_excursionoption");

  const order = useApiMutation(
    (ids: number[]) =>
      unwrap(client.POST("/api/members/excursion-options/order", { body: { kind, ids } })),
    { invalidate: [KEY], onError: (e: Error) => toast.error(e.message) },
  );

  return (
    <QueryBoundary query={query}>
      {(all: ExcursionOption[]) => {
        const rows = all.filter((o) => o.kind === kind);
        const move = (index: number, by: -1 | 1) => {
          const ids = rows.map((o) => o.id);
          [ids[index], ids[index + by]] = [ids[index + by], ids[index]];
          order.mutate(ids);
        };
        return (
          <>
            <DataTable
              rows={rows}
              rowKey={(o) => o.id}
              empty="Noch keine Einträge."
              columns={[
                { header: "Name", cell: (o) => o.name },
                ...(kind === "venue"
                  ? [{ header: "PLZ / Ort", cell: (o: ExcursionOption) => venuePlace(o) || "—" }]
                  : []),
                {
                  header: "Status",
                  cell: (o) =>
                    o.active ? <Badge tone="success">aktiv</Badge> : <Badge>inaktiv</Badge>,
                },
                ...(mayChange
                  ? [
                      {
                        header: "",
                        className: "inline-actions",
                        cell: (o: ExcursionOption) => {
                          const index = rows.indexOf(o);
                          return (
                            <div className="row-actions">
                              <Button
                                variant="ghost"
                                aria-label={`${o.name} nach oben`}
                                disabled={index === 0 || order.isPending}
                                onClick={() => move(index, -1)}
                              >
                                ↑
                              </Button>
                              <Button
                                variant="ghost"
                                aria-label={`${o.name} nach unten`}
                                disabled={index === rows.length - 1 || order.isPending}
                                onClick={() => move(index, 1)}
                              >
                                ↓
                              </Button>
                              <Button variant="ghost" onClick={() => setEditing(o)}>
                                Bearbeiten
                              </Button>
                            </div>
                          );
                        },
                      },
                    ]
                  : []),
              ]}
            />
            {editing && <EditOptionModal option={editing} onClose={() => setEditing(null)} />}
          </>
        );
      }}
    </QueryBoundary>
  );
}

/**
 * All six lists on one tab ("Webseite"), each with its own heading and add
 * button: they are edited rarely and are easier to compare side by side than
 * spread over six tabs.
 */
export function ExcursionOptionLists({
  query,
}: {
  query: ReturnType<typeof useExcursionOptions>;
}) {
  const { can } = usePermissions();
  const [adding, setAdding] = useState<ExcursionOptionKind | null>(null);
  return (
    <div className="option-lists">
      <p className="fieldset-help">
        Aus diesen Listen wählen Leitende, wenn sie eine Ausfahrt für die Webseite beschreiben.
      </p>
      {EXCURSION_OPTION_LISTS.map((list) => (
        <section key={list.kind} className="inline-section" aria-label={list.label}>
          <div className="inline-head">
            <h3 className="fieldset-title">{list.label}</h3>
            {can("members.add_excursionoption") && (
              <Button
                variant="ghost"
                aria-label={`${list.label}: Eintrag hinzufügen`}
                onClick={() => setAdding(list.kind)}
              >
                + Eintrag
              </Button>
            )}
          </div>
          <ExcursionOptionTable kind={list.kind} query={query} />
        </section>
      ))}
      {adding && <NewExcursionOptionModal kind={adding} onClose={() => setAdding(null)} />}
    </div>
  );
}

export function NewExcursionOptionModal({
  kind,
  onClose,
}: {
  kind: ExcursionOptionKind;
  onClose: () => void;
}) {
  const toast = useToast();
  const [name, setName] = useState("");
  const [place, setPlace] = useState("");
  const [postcode, setPostcode] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const create = useApiMutation(
    () =>
      unwrap(
        client.POST("/api/members/excursion-options", {
          // Only a venue has a place.
          body: {
            kind,
            name,
            active: true,
            place: kind === "venue" ? place : "",
            postcode: kind === "venue" ? postcode : "",
          },
        }),
      ),
    {
      invalidate: [KEY],
      onSuccess: () => {
        toast.success("Eintrag angelegt.");
        onClose();
      },
      onError: (e: Error) => {
        if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
        toast.error(e.message);
      },
    },
  );

  return (
    <Modal title={`Neuer Eintrag: ${excursionOptionList(kind).label}`} onClose={onClose}>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          setFieldErrors({});
          create.mutate(undefined);
        }}
      >
        <Field label="Name">
          <input
            autoFocus
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
            maxLength={100}
          />
        </Field>
        {kind === "venue" && (
          <PlaceFields
            place={place}
            postcode={postcode}
            onPlace={setPlace}
            onPostcode={setPostcode}
          />
        )}
        <FieldErrors errors={fieldErrors} />
        <div className="row-actions">
          <Button type="submit" busy={create.isPending} disabled={!name.trim()}>
            Anlegen
          </Button>
          <Button variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function EditOptionModal({ option, onClose }: { option: ExcursionOption; onClose: () => void }) {
  const toast = useToast();
  const confirm = useConfirmDialog();
  const { can } = usePermissions();
  const [name, setName] = useState(option.name);
  const [place, setPlace] = useState(option.place ?? "");
  const [postcode, setPostcode] = useState(option.postcode ?? "");
  const [active, setActive] = useState(option.active);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const path = { params: { path: { option_id: option.id } } };

  const save = useApiMutation(
    () =>
      unwrap(
        client.PATCH("/api/members/excursion-options/{option_id}", {
          ...path,
          body: { name, active, ...(option.kind === "venue" ? { place, postcode } : {}) },
        }),
      ),
    {
      invalidate: [KEY],
      onSuccess: () => {
        toast.success("Gespeichert.");
        onClose();
      },
      onError: (e: Error) => {
        if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
        toast.error(e.message);
      },
    },
  );

  const remove = useApiMutation(
    () => unwrap(client.DELETE("/api/members/excursion-options/{option_id}", path)),
    {
      invalidate: [KEY],
      onSuccess: () => {
        toast.success("Gelöscht.");
        onClose();
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  return (
    <Modal title="Eintrag bearbeiten" onClose={onClose}>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          setFieldErrors({});
          save.mutate(undefined);
        }}
      >
        <Field label="Name">
          <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={100} />
        </Field>
        {option.kind === "venue" && (
          <PlaceFields
            place={place}
            postcode={postcode}
            onPlace={setPlace}
            onPostcode={setPostcode}
          />
        )}
        <label
          className="field"
          style={{ flexDirection: "row", alignItems: "center", gap: "0.5rem" }}
        >
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
          <span className="field-label">Aktiv</span>
        </label>
        <p className="muted">
          Inaktive Einträge werden bei neuen Ausfahrten nicht mehr angeboten, bleiben aber bei
          Ausfahrten erhalten, die sie schon verwenden.
        </p>
        <FieldErrors errors={fieldErrors} />
        <div className="row-actions">
          <Button type="submit" busy={save.isPending} disabled={!name.trim()}>
            Speichern
          </Button>
          <Button variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
          {can("members.delete_excursionoption") && (
            <Button
              variant="danger"
              busy={remove.isPending}
              onClick={async () => {
                const ok = await confirm({
                  message:
                    `„${option.name}“ wirklich löschen? Soll der Eintrag nur nicht mehr ` +
                    "angeboten werden, reicht es, ihn zu deaktivieren.",
                  danger: true,
                  confirmLabel: "Löschen",
                });
                if (ok) remove.mutate(undefined);
              }}
            >
              Löschen
            </Button>
          )}
        </div>
      </form>
    </Modal>
  );
}

function FieldErrors({ errors }: { errors: Record<string, string[]> }) {
  const messages = Object.values(errors).flat();
  if (messages.length === 0) return null;
  return <div className="field-error">{messages.join(" ")}</div>;
}
