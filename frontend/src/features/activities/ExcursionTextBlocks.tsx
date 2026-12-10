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

export type ExcursionTextBlock = components["schemas"]["ExcursionTextBlockOut"];

/** The long text fields of an excursion that offer ready-made texts. */
export const TEXT_BLOCK_FIELDS = [
  { field: "prerequisites", label: "Voraussetzungen" },
  { field: "equipment", label: "Ausrüstung" },
  { field: "prices", label: "Preise" },
  { field: "travel_notes", label: "Anreisehinweise" },
] as const;

export type TextBlockField = (typeof TEXT_BLOCK_FIELDS)[number]["field"];

const KEY = ["excursion-text-blocks"];

export function useExcursionTextBlocks(enabled: boolean) {
  return useApiQuery(KEY, () => unwrap(client.GET("/api/members/excursion-text-blocks")), {
    enabled,
  });
}

/**
 * The text blocks of all four fields on the Webseite tab, below the lists:
 * each field with its blocks in order and its own add button.
 */
export function ExcursionTextBlockLists() {
  const { can } = usePermissions();
  const query = useExcursionTextBlocks(true);
  const [adding, setAdding] = useState<TextBlockField | null>(null);
  const [editing, setEditing] = useState<ExcursionTextBlock | null>(null);
  const mayChange = can("members.change_excursionoption");
  const toast = useToast();
  const order = useApiMutation(
    (body: { field: string; ids: number[] }) =>
      unwrap(client.POST("/api/members/excursion-text-blocks/order", { body })),
    { invalidate: [KEY], onError: (e: Error) => toast.error(e.message) },
  );

  return (
    <div className="option-lists">
      <h2 className="fieldset-title">Textbausteine</h2>
      <p className="fieldset-help">
        Fertige Texte, die Leitende mit einem Klick in ein Feld übernehmen und danach anpassen
        können. Ein Pflichtbaustein muss unverändert im Feld stehen, bevor die Ausfahrt angeboten
        werden kann.
      </p>
      <QueryBoundary query={query}>
        {(all: ExcursionTextBlock[]) => (
          <>
            {TEXT_BLOCK_FIELDS.map(({ field, label }) => {
              const rows = all.filter((b) => b.field === field);
              const move = (index: number, by: -1 | 1) => {
                const ids = rows.map((b) => b.id);
                [ids[index], ids[index + by]] = [ids[index + by], ids[index]];
                order.mutate({ field, ids });
              };
              return (
                <section key={field} className="inline-section" aria-label={label}>
                  <div className="inline-head">
                    <h3 className="fieldset-title">{label}</h3>
                    {can("members.add_excursionoption") && (
                      <Button
                        variant="ghost"
                        aria-label={`${label}: Textbaustein hinzufügen`}
                        onClick={() => setAdding(field)}
                      >
                        + Textbaustein
                      </Button>
                    )}
                  </div>
                  <DataTable
                    rows={rows}
                    rowKey={(b) => b.id}
                    empty="Noch keine Textbausteine."
                    columns={[
                      { header: "Titel", cell: (b) => b.title },
                      {
                        header: "Status",
                        cell: (b) => (
                          <span className="row-actions">
                            {b.required && <Badge tone="warning">Pflicht</Badge>}
                            {b.active ? (
                              <Badge tone="success">aktiv</Badge>
                            ) : (
                              <Badge>inaktiv</Badge>
                            )}
                          </span>
                        ),
                      },
                      ...(mayChange
                        ? [
                            {
                              header: "",
                              className: "inline-actions",
                              cell: (b: ExcursionTextBlock) => {
                                const index = rows.indexOf(b);
                                return (
                                  <div className="row-actions">
                                    <Button
                                      variant="ghost"
                                      aria-label={`${b.title} nach oben`}
                                      disabled={index === 0 || order.isPending}
                                      onClick={() => move(index, -1)}
                                    >
                                      ↑
                                    </Button>
                                    <Button
                                      variant="ghost"
                                      aria-label={`${b.title} nach unten`}
                                      disabled={index === rows.length - 1 || order.isPending}
                                      onClick={() => move(index, 1)}
                                    >
                                      ↓
                                    </Button>
                                    <Button variant="ghost" onClick={() => setEditing(b)}>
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
                </section>
              );
            })}
          </>
        )}
      </QueryBoundary>
      {adding && <TextBlockModal field={adding} onClose={() => setAdding(null)} />}
      {editing && (
        <TextBlockModal
          field={editing.field as TextBlockField}
          block={editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  );
}

/** Create a block for `field`, or change `block`. */
function TextBlockModal({
  field,
  block,
  onClose,
}: {
  field: TextBlockField;
  block?: ExcursionTextBlock;
  onClose: () => void;
}) {
  const toast = useToast();
  const confirm = useConfirmDialog();
  const { can } = usePermissions();
  const [title, setTitle] = useState(block?.title ?? "");
  const [text, setText] = useState(block?.text ?? "");
  const [required, setRequired] = useState(block?.required ?? false);
  const [active, setActive] = useState(block?.active ?? true);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const label = TEXT_BLOCK_FIELDS.find((f) => f.field === field)!.label;

  const values = {
    title,
    text,
    required,
    active,
  };
  const onError = (e: Error) => {
    if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
    toast.error(e.message);
  };
  const save = useApiMutation(
    () =>
      block
        ? unwrap(
            client.PATCH("/api/members/excursion-text-blocks/{block_id}", {
              params: { path: { block_id: block.id } },
              body: values,
            }),
          )
        : unwrap(client.POST("/api/members/excursion-text-blocks", { body: { field, ...values } })),
    {
      invalidate: [KEY],
      onSuccess: () => {
        toast.success(block ? "Gespeichert." : "Textbaustein angelegt.");
        onClose();
      },
      onError,
    },
  );
  const remove = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/members/excursion-text-blocks/{block_id}", {
          params: { path: { block_id: block!.id } },
        }),
      ),
    {
      invalidate: [KEY],
      onSuccess: () => {
        toast.success("Gelöscht.");
        onClose();
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const checkbox = (checked: boolean, onChange: (v: boolean) => void, caption: string) => (
    <label className="field" style={{ flexDirection: "row", alignItems: "center", gap: "0.5rem" }}>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span className="field-label">{caption}</span>
    </label>
  );

  return (
    <Modal
      title={block ? "Textbaustein bearbeiten" : `Neuer Textbaustein: ${label}`}
      onClose={onClose}
    >
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          setFieldErrors({});
          save.mutate(undefined);
        }}
      >
        <Field label="Titel" hint="Steht auf dem Knopf, mit dem Leitende den Text übernehmen.">
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
            maxLength={100}
          />
        </Field>
        <Field
          label="Text"
          hint="Mit Markdown formatierbar, z. B. **fett** oder eine Liste mit „- “."
        >
          <textarea value={text} onChange={(e) => setText(e.target.value)} required rows={6} />
        </Field>
        {checkbox(required, setRequired, "Pflicht: muss unverändert im Feld stehen")}
        {block && checkbox(active, setActive, "Aktiv")}
        {Object.values(fieldErrors).flat().length > 0 && (
          <div className="field-error">{Object.values(fieldErrors).flat().join(" ")}</div>
        )}
        <div className="row-actions">
          <Button type="submit" busy={save.isPending} disabled={!title.trim() || !text.trim()}>
            {block ? "Speichern" : "Anlegen"}
          </Button>
          <Button variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
          {block && can("members.delete_excursionoption") && (
            <Button
              variant="danger"
              busy={remove.isPending}
              onClick={async () => {
                const ok = await confirm({
                  message:
                    `„${block.title}“ wirklich löschen? Ausfahrten behalten den Text, den sie ` +
                    "schon übernommen haben.",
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
