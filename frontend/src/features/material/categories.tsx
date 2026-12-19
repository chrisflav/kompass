import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { ApiError, client, unwrap } from "../../api/http";
import { usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import {
  Button,
  DataTable,
  Field,
  Modal,
  PageHeader,
  QueryBoundary,
  useConfirmDialog,
  useToast,
} from "../../components/ui";
import type { components } from "../../api/schema";
import { BASE, errorText, MATERIAL, StockTabs } from "./shared";

type TagOut = components["schemas"]["TagOut"];

/**
 * The tags, each with the types that carry it. The material team adds,
 * renames and deletes them here, and takes a tag off a type, without a page
 * of each tag's own (taxis #694).
 */
export function CategoriesList() {
  const { can } = usePermissions();
  const inventory = can("equipment.manage_inventory");
  const toast = useToast();
  const confirm = useConfirmDialog();
  const [creating, setCreating] = useState(false);
  const [renaming, setRenaming] = useState<TagOut | null>(null);
  const query = useApiQuery(["material", "categories"], () =>
    unwrap(client.GET("/api/material/categories")),
  );
  const rows = query.data ?? [];

  const config: ListViewConfig<TagOut> = useMemo(
    () => ({
      search: (c) => [c.name, ...c.product_types.map((t) => t.name)],
      sort: { name: (c) => c.name, count: (c) => c.product_types.length },
      defaultSort: { key: "name", dir: "asc" },
    }),
    [],
  );
  const view = useListView(rows, config);

  // Tags are on the types' cards and pages too, so every material query is refreshed.
  const remove = useApiMutation(
    (tag: TagOut) =>
      unwrap(
        client.DELETE("/api/material/categories/{category_id}", {
          params: { path: { category_id: tag.id } },
        }),
      ),
    {
      invalidate: [MATERIAL],
      onSuccess: () => toast.success("Tag gelöscht."),
      onError: (e) => toast.error(errorText(e)),
    },
  );
  const untag = useApiMutation(
    ({ tag, type }: { tag: TagOut; type: TagOut["product_types"][number] }) =>
      unwrap(
        client.DELETE("/api/material/categories/{category_id}/types/{type_id}", {
          params: { path: { category_id: tag.id, type_id: type.id } },
        }),
      ),
    {
      invalidate: [MATERIAL],
      onSuccess: (_tag, { tag, type }) => toast.success(`${type.name} hat den Tag ${tag.name} nicht mehr.`),
      onError: (e) => toast.error(errorText(e)),
    },
  );

  return (
    <div>
      <PageHeader
        breadcrumbs={[
          { label: "Material", to: BASE },
          { label: "Materialverwaltung", to: `${BASE}/stock` },
          { label: "Tags" },
        ]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={inventory && <Button onClick={() => setCreating(true)}>Neuer Tag</Button>}
      />
      <StockTabs />
      {creating && (
        <Modal title="Neuer Tag" onClose={() => setCreating(false)}>
          <CategoryForm
            initial={{ name: "" }}
            submitLabel="Anlegen"
            onSubmit={(body) => unwrap(client.POST("/api/material/categories", { body }))}
            // The new tag shows in the list; one stays where one was.
            onSuccess={() => setCreating(false)}
            onCancel={() => setCreating(false)}
          />
        </Modal>
      )}
      {renaming && (
        <Modal title={`Tag ${renaming.name} umbenennen`} onClose={() => setRenaming(null)}>
          <CategoryForm
            initial={{ name: renaming.name }}
            submitLabel="Speichern"
            onSubmit={(body) =>
              unwrap(
                client.PUT("/api/material/categories/{category_id}", {
                  params: { path: { category_id: renaming.id } },
                  body,
                }),
              )
            }
            onSuccess={() => setRenaming(null)}
            onCancel={() => setRenaming(null)}
          />
        </Modal>
      )}
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Keine Tags vorhanden.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(c) => c.id}
            sort={view.sort}
            onSort={view.toggleSort}
            columns={[
              { header: "Name", cell: (c) => c.name, sortKey: "name" },
              {
                header: "Materialtypen",
                sortKey: "count",
                cell: (c) =>
                  c.product_types.length === 0 ? (
                    <span className="muted">—</span>
                  ) : (
                    <span className="badge-row">
                      {c.product_types.map((t) => (
                        <span key={t.id} className="tag-chip">
                          <Link to={`${BASE}/types/${t.id}`}>{t.name}</Link>
                          {inventory && (
                            <button
                              type="button"
                              className="link-button"
                              aria-label={`Tag ${c.name} von ${t.name} entfernen`}
                              title="Tag entfernen"
                              disabled={untag.isPending}
                              onClick={() => untag.mutate({ tag: c, type: t })}
                            >
                              ×
                            </button>
                          )}
                        </span>
                      ))}
                    </span>
                  ),
              },
              ...(inventory
                ? [
                    {
                      header: "",
                      className: "inline-actions",
                      cell: (c: TagOut) => (
                        <span className="row-actions">
                          <Button variant="ghost" aria-label={`${c.name} umbenennen`} onClick={() => setRenaming(c)}>
                            Umbenennen
                          </Button>
                          <Button
                            variant="ghost"
                            aria-label={`${c.name} löschen`}
                            busy={remove.isPending && remove.variables?.id === c.id}
                            onClick={async () => {
                              const message =
                                c.product_types.length === 0
                                  ? `Tag ${c.name} löschen?`
                                  : `Tag ${c.name} löschen? Er wird von ${
                                      c.product_types.length === 1
                                        ? "einem Materialtyp"
                                        : `${c.product_types.length} Materialtypen`
                                    } entfernt.`;
                              if (await confirm({ message, danger: true, confirmLabel: "Löschen" }))
                                remove.mutate(c);
                            }}
                          >
                            Löschen
                          </Button>
                        </span>
                      ),
                    },
                  ]
                : []),
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- form ---------------------------------------------------------------- */

type CategoryFormState = components["schemas"]["TagIn"];

function CategoryForm({
  initial,
  submitLabel,
  onSubmit,
  onSuccess,
  onCancel,
}: {
  initial: CategoryFormState;
  submitLabel: string;
  onSubmit: (body: CategoryFormState) => Promise<TagOut>;
  onSuccess: (c: TagOut) => void;
  onCancel: () => void;
}) {
  const toast = useToast();
  const [form, setForm] = useState<CategoryFormState>(initial);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  const mutation = useApiMutation((body: CategoryFormState) => onSubmit(body), {
    invalidate: [MATERIAL],
    onSuccess: (c) => {
      toast.success("Gespeichert.");
      onSuccess(c);
    },
    onError: (e: Error) => {
      if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
      toast.error(e.message);
    },
  });

  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        mutation.mutate(form);
      }}
    >
      <Field label="Name">
        <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required autoFocus />
        {fieldErrors.name && <div className="field-error">{fieldErrors.name.join(" ")}</div>}
      </Field>
      <div className="row-actions">
        <Button type="submit" busy={mutation.isPending}>
          {submitLabel}
        </Button>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
