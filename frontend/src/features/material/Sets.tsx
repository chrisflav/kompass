import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { ApiError, client, unwrap } from "../../api/http";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import {
  Button,
  DataTable,
  Field,
  Modal,
  PageHeader,
  QueryBoundary,
  Select,
  useToast,
} from "../../components/ui";
import { SetEntryModal } from "./TypeDetail";
import {
  BASE,
  errorText,
  MATERIAL,
  ModalActions,
  StockTabs,
  useMaterialRoles,
  type ProductTypeCard,
  type SetEntryOut,
} from "./shared";

function composition(type: ProductTypeCard): string {
  return type.set_entries.map((e) => `${e.per_set} × ${e.product_type.name}`).join(", ");
}

/**
 * The sets of the Materialverwaltung: types made of pieces of other types. The
 * material team puts them together here, where it keeps the rest of the stock,
 * rather than on each type's page only (taxis #693).
 */
export function Sets() {
  const navigate = useNavigate();
  const roles = useMaterialRoles();
  const query = useApiQuery(["material", "types", "sets"], () =>
    unwrap(client.GET("/api/material/types")),
  );
  const rows = (query.data ?? []).filter((t) => t.set_entries.length > 0);
  const [editing, setEditing] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
  const config: ListViewConfig<ProductTypeCard> = useMemo(
    () => ({
      search: (t) => [t.name, ...t.set_entries.map((e) => e.product_type.name)],
      sort: { name: (t) => t.name },
      defaultSort: { key: "name", dir: "asc" },
    }),
    [],
  );
  const view = useListView(rows, config);
  // Read from the list, so the editor shows each change once it is saved.
  const edited = (query.data ?? []).find((t) => t.id === editing);

  return (
    <div>
      <PageHeader
        breadcrumbs={[
          { label: "Material", to: BASE },
          { label: "Materialverwaltung", to: `${BASE}/stock` },
          { label: "Sätze" },
        ]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={roles.inventory && <Button onClick={() => setCreating(true)}>Neuer Satz</Button>}
      />
      <StockTabs />
      <p className="muted small">
        Ein Satz besteht aus Teilen anderer Produkte. Wer ihn in den Korb legt, bekommt sie alle; jedes
        Teil lässt sich weiter auch einzeln ausleihen.
      </p>
      <ListToolbar view={view} />
      <QueryBoundary query={query}>
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(t) => t.id}
            onRowClick={(t) => (roles.inventory ? setEditing(t.id) : navigate(`${BASE}/types/${t.id}`))}
            sort={view.sort}
            onSort={view.toggleSort}
            empty="Noch kein Satz."
            columns={[
              { header: "Satz", cell: (t) => t.name, sortKey: "name" },
              { header: "Besteht aus", cell: composition },
              { header: "Heute frei", cell: (t) => t.sets ?? t.available },
            ]}
          />
        )}
      </QueryBoundary>
      {edited && <SetEditor type={edited} onClose={() => setEditing(null)} />}
      {creating && (
        <NewSetModal
          onClose={() => setCreating(false)}
          onCreated={(id) => {
            setCreating(false);
            setEditing(id);
          }}
        />
      )}
    </div>
  );
}

/** The types a set is made of: change how many of each, take one out, add another. */
function SetEditor({ type, onClose }: { type: ProductTypeCard; onClose: () => void }) {
  const [entry, setEntry] = useState<SetEntryOut | "new" | null>(null);
  if (entry) {
    return (
      <SetEntryModal type={type} entry={entry === "new" ? null : entry} onClose={() => setEntry(null)} />
    );
  }
  return (
    <Modal title={`Satz ${type.name}`} onClose={onClose}>
      <div className="stack">
        <DataTable
          rows={type.set_entries}
          rowKey={(e) => e.id}
          onRowClick={(e) => setEntry(e)}
          empty="Der Satz ist leer: füge die Produkte hinzu, aus denen er besteht."
          columns={[
            { header: "Produkt", cell: (e) => e.product_type.name },
            { header: "Im Satz", cell: (e) => e.per_set },
            { header: "Heute frei", cell: (e) => e.available },
          ]}
        />
        <ModalActions>
          <Button variant="ghost" onClick={() => setEntry("new")}>
            Produkt hinzufügen
          </Button>
          <Link className="btn ghost" to={`${BASE}/types/${type.id}`}>
            Zum Produkt
          </Link>
          <Button variant="ghost" onClick={onClose}>
            Schließen
          </Button>
        </ModalActions>
      </div>
    </Modal>
  );
}

/** A new set: its name and the first type it is made of. */
function NewSetModal({ onClose, onCreated }: { onClose: () => void; onCreated: (id: number) => void }) {
  const toast = useToast();
  const [name, setName] = useState("");
  const [member, setMember] = useState("");
  const [perSet, setPerSet] = useState("1");
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const types = useApiQuery(["material", "types", "set-candidates"], () =>
    unwrap(client.GET("/api/material/types")),
  );
  // As on a type's page: sets are not nested, and their types' pieces have IDs.
  const options = (types.data ?? [])
    .filter((t) => t.set_entries.length === 0 && t.sizes.length === 0)
    .map((t) => ({ value: t.id, label: t.name }));
  const create = useApiMutation(
    async () => {
      const type = await unwrap(
        client.POST("/api/material/types", {
          body: {
            name: name.trim(),
            is_psa: false,
            manufacturer: "",
            product_group: "",
            description: "",
            article_number: "",
            inspection_interval_days: null,
            hidden: false,
            tags: [],
          },
        }),
      );
      try {
        await unwrap(
          client.POST("/api/material/types/{type_id}/set-entries", {
            params: { path: { type_id: type.id } },
            body: { product_type: Number(member), per_set: Number(perSet) || 0, position: 1 },
          }),
        );
      } catch (e) {
        // Without its first type it is no set: do not leave an empty type behind.
        try {
          await unwrap(
            client.DELETE("/api/material/types/{type_id}", { params: { path: { type_id: type.id } } }),
          );
        } catch (removal) {
          toast.error(
            `Das Produkt „${type.name}“ ist angelegt, aber ließ sich nicht wieder löschen: ${errorText(removal)} Lösche es im Materialbrowser.`,
          );
        }
        throw e;
      }
      return type;
    },
    {
      invalidate: [MATERIAL],
      onSuccess: (type) => {
        toast.success(`Satz ${type.name} angelegt.`);
        onCreated(type.id);
      },
      onError: (e) => {
        if (e instanceof ApiError) setErrors(e.fieldErrors);
        toast.error(errorText(e));
      },
    },
  );
  return (
    <Modal title="Neuer Satz" onClose={onClose}>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          setErrors({});
          create.mutate(undefined);
        }}
      >
        <Field label="Name des Satzes">
          <input value={name} onChange={(e) => setName(e.target.value)} required />
          {errors.name && <div className="field-error">{errors.name.join(" ")}</div>}
        </Field>
        <Field label="Besteht aus">
          <Select value={member} onChange={setMember} placeholder="Produkt wählen…" options={options} />
          {errors.product_type && <div className="field-error">{errors.product_type.join(" ")}</div>}
        </Field>
        <Field label="Im Satz">
          <input type="number" min={1} value={perSet} onChange={(e) => setPerSet(e.target.value)} />
          {errors.per_set && <div className="field-error">{errors.per_set.join(" ")}</div>}
        </Field>
        <p className="muted small">Weitere Produkte fügst du danach hinzu.</p>
        <ModalActions>
          <Button type="submit" busy={create.isPending} disabled={!name.trim() || !member}>
            Anlegen
          </Button>
          <Button variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}
