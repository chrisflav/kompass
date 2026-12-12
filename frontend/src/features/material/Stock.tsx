import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { client, unwrap } from "../../api/http";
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
  useRowSelection,
  useToast,
} from "../../components/ui";
import { AddPartsModal } from "./TypeDetail";
import {
  BASE,
  errorText,
  MATERIAL,
  ModalActions,
  PartStatus,
  HandOverModal,
  StockTabs,
  useMaterialRoles,
  whereabouts,
  Whereabouts,
  type PartBrief,
} from "./shared";

function options(rows: PartBrief[], pick: (p: PartBrief) => { id: number; name: string } | null) {
  const seen = new Map<number, string>();
  rows.forEach((p) => {
    const o = pick(p);
    if (o) seen.set(o.id, o.name);
  });
  return [...seen]
    .sort((a, b) => a[1].localeCompare(b[1]))
    .map(([id, name]) => ({ value: String(id), label: name }));
}

/** Every piece, filterable, with a batch hand-over (issue #449). */
export function Stock() {
  const navigate = useNavigate();
  const roles = useMaterialRoles();
  const query = useApiQuery(["material", "parts"], () => unwrap(client.GET("/api/material/parts")));
  const rows = query.data ?? [];
  const selection = useRowSelection<number>();
  const [transferring, setTransferring] = useState(false);
  const [creating, setCreating] = useState<"" | "parts" | "product">("");

  const config: ListViewConfig<PartBrief> = useMemo(
    () => ({
      search: (p) => [p.label, p.product_type.name, p.serial_number, p.psa_id],
      filters: [
        {
          key: "type",
          label: "Produkt",
          options: options(rows, (p) => p.product_type),
          match: (p, v) => String(p.product_type.id) === v,
        },
        {
          key: "group",
          label: "Gruppe",
          options: [{ value: "none", label: "Sektion" }, ...options(rows, (p) => p.group)],
          match: (p, v) => (v === "none" ? p.group === null : String(p.group?.id) === v),
        },
        {
          key: "holder",
          label: "Bei",
          options: options(rows, (p) => p.holder),
          match: (p, v) => String(p.holder?.id) === v,
        },
        {
          key: "location",
          label: "Ort",
          options: options(rows, (p) => p.location),
          match: (p, v) => String(p.location?.id) === v,
        },
        {
          key: "status",
          label: "Status",
          options: [
            { value: "active", label: "aktiv" },
            { value: "inspection_due", label: "Prüfung fällig" },
            { value: "lent", label: "verliehen" },
          ],
          match: (p, v) => (v === "lent" ? p.lent_until !== null : p.status === v),
        },
      ],
      sort: {
        type: (p) => p.product_type.name,
        label: (p) => p.label,
        where: (p) => whereabouts(p),
      },
      defaultSort: { key: "type", dir: "asc" },
    }),
    [rows],
  );
  const view = useListView(rows, config);

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Material", to: BASE }, { label: "Bestand" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={
          <>
            {selection.count > 0 && (
              <Button variant="ghost" onClick={() => setTransferring(true)}>
                {selection.count} übergeben
              </Button>
            )}
            {roles.inventory && (
              <>
                <Button variant="ghost" onClick={() => setCreating("parts")}>
                  Teile anlegen
                </Button>
                <Button onClick={() => setCreating("product")}>Produkt anlegen</Button>
              </>
            )}
          </>
        }
      />
      <StockTabs />
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Noch kein Material.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(p) => p.id}
            onRowClick={(p) => navigate(`${BASE}/parts/${p.id}`)}
            sort={view.sort}
            onSort={view.toggleSort}
            selection={{
              selected: selection.selected,
              onToggle: (k) => selection.toggle(k as number),
              onToggleAll: (ks) => selection.toggleAll(ks as number[]),
            }}
            columns={[
              { header: "Produkt", cell: (p) => p.product_type.name, sortKey: "type" },
              { header: "ID", cell: (p) => <span className="mono">{p.label}</span>, sortKey: "label" },
              { header: "Gehört", cell: (p) => p.group?.name ?? "Sektion" },
              { header: "Wo", cell: (p) => <Whereabouts part={p} />, sortKey: "where" },
              { header: "Status", cell: (p) => <PartStatus status={p.status} /> },
            ]}
          />
        )}
      </QueryBoundary>
      {transferring && (
        <HandOverModal
          parts={rows.filter((p) => selection.selected.has(p.id))}
          onClose={() => setTransferring(false)}
          onDone={() => {
            setTransferring(false);
            selection.clear();
          }}
        />
      )}
      {creating && (
        <NewPartsModal fresh={creating === "product"} onClose={() => setCreating("")} />
      )}
    </div>
  );
}

/**
 * Pick a product (or create one), then add its pieces, built into ``parent``
 * if given. ``fresh`` opens straight on the form for a new product.
 */
export function NewPartsModal({
  parent,
  fresh = false,
  onClose,
}: {
  parent?: Pick<PartBrief, "id" | "label" | "product_type">;
  fresh?: boolean;
  onClose: () => void;
}) {
  const toast = useToast();
  const types = useApiQuery(["material", "types", "all"], () =>
    unwrap(client.GET("/api/material/types")),
  );
  const [typeId, setTypeId] = useState("");
  const [creatingNew, setCreatingNew] = useState(fresh);
  const [form, setForm] = useState({
    name: "",
    manufacturer: "",
    product_group: "",
    description: "",
    is_psa: false,
  });
  const set = (key: keyof typeof form) => (value: string | boolean) =>
    setForm((f) => ({ ...f, [key]: value }));
  const create = useApiMutation(
    () => unwrap(client.POST("/api/material/types", {
          body: {
            ...form,
            name: form.name.trim(),
            article_number: "",
            inspection_interval_days: 365,
            hidden: false,
            tags: [],
          },
        })),
    {
      invalidate: [MATERIAL],
      onSuccess: (t) => setTypeId(String(t.id)),
      onError: (e) => toast.error(errorText(e)),
    },
  );
  const chosen = (types.data ?? []).find((t) => String(t.id) === typeId);
  if (chosen) return <AddPartsModal type={chosen} parent={parent} onClose={onClose} />;
  if (creatingNew)
    return (
      <Modal title="Produkt anlegen" onClose={onClose}>
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            if (form.name.trim()) create.mutate(undefined);
          }}
        >
          <Field label="Produktname">
            <input value={form.name} onChange={(e) => set("name")(e.target.value)} />
          </Field>
          <Field label="Hersteller">
            <input value={form.manufacturer} onChange={(e) => set("manufacturer")(e.target.value)} />
          </Field>
          <Field label="Produktgruppe">
            <input value={form.product_group} onChange={(e) => set("product_group")(e.target.value)} />
          </Field>
          <Field label="Beschreibung">
            <textarea
              rows={2}
              value={form.description}
              onChange={(e) => set("description")(e.target.value)}
            />
          </Field>
          <label className="inline-check">
            <input
              type="checkbox"
              checked={form.is_psa}
              onChange={(e) => set("is_psa")(e.target.checked)}
            />
            persönliche Schutzausrüstung (PSA)
          </label>
          <p className="muted small">Danach legst du die Teile dieses Produkts an.</p>
          <ModalActions>
            <Button type="submit" busy={create.isPending} disabled={!form.name.trim()}>
              Produkt anlegen
            </Button>
            <Button variant="ghost" onClick={fresh ? onClose : () => setCreatingNew(false)}>
              {fresh ? "Abbrechen" : "Zurück"}
            </Button>
          </ModalActions>
        </form>
      </Modal>
    );
  return (
    <Modal title="Teile anlegen" onClose={onClose}>
      <QueryBoundary query={types}>
        {(rows) => (
          <div className="stack">
            <Field label="Produkt">
              <Select
                value={typeId}
                onChange={setTypeId}
                placeholder="Produkt wählen…"
                options={rows.map((t) => ({ value: t.id, label: t.name }))}
              />
            </Field>
            <ModalActions>
              <Button variant="ghost" onClick={() => setCreatingNew(true)}>
                Neues Produkt anlegen
              </Button>
              <Button variant="ghost" onClick={onClose}>
                Abbrechen
              </Button>
            </ModalActions>
          </div>
        )}
      </QueryBoundary>
    </Modal>
  );
}
