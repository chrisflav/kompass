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
  SuggestInput,
  useRowSelection,
  useToast,
} from "../../components/ui";
import { AddPartsModal } from "./TypeDetail";
import {
  BASE,
  errorText,
  MATERIAL,
  ModalActions,
  postMultipart,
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
  const [creating, setCreating] = useState(false);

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
        breadcrumbs={[{ label: "Material", to: BASE }, { label: "Materialverwaltung" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={
          <>
            {selection.count > 0 && (
              <Button variant="ghost" onClick={() => setTransferring(true)}>
                {selection.count} übergeben
              </Button>
            )}
            {roles.inventory && <Button onClick={() => setCreating(true)}>Teile anlegen</Button>}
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
      {creating && <NewPartsModal onClose={() => setCreating(false)} />}
    </div>
  );
}

/** Pick a product (or create one), then add its pieces. */
function NewPartsModal({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  const types = useApiQuery(["material", "types", "all"], () =>
    unwrap(client.GET("/api/material/types")),
  );
  const [typeId, setTypeId] = useState("");
  const [creatingNew, setCreatingNew] = useState(false);
  const [form, setForm] = useState({
    name: "",
    manufacturer: "",
    product_group: "",
    description: "",
    is_psa: false,
    usage_years: "",
    article_number: "",
  });
  const [manual, setManual] = useState<File | undefined>();
  // PSA needs its manual and how long it may be used before it is retired.
  const missing = [
    !form.name.trim() && "den Produktnamen",
    form.is_psa && !manual && "die Gebrauchsanleitung",
    form.is_psa && !(Number(form.usage_years) > 0) && "die Nutzungsdauer",
  ].filter(Boolean) as string[];
  const set = (key: keyof typeof form) => (value: string | boolean) =>
    setForm((f) => ({ ...f, [key]: value }));
  // The groups and manufacturers already in use, for the new product to match.
  const known = (pick: (t: { product_group: string; manufacturer: string }) => string) =>
    [...new Set((types.data ?? []).map((t) => pick(t).trim()).filter(Boolean))].sort((a, b) =>
      a.localeCompare(b, "de"),
    );
  const create = useApiMutation(
    async () => {
      const created = await unwrap(
        client.POST("/api/material/types", {
          body: {
            ...form,
            usage_years: form.usage_years ? Number(form.usage_years) : null,
            name: form.name.trim(),
            manufacturer: form.manufacturer.trim(),
            product_group: form.product_group.trim(),
            article_number: form.article_number.trim(),
            // Only PSA is inspected; the server clears the interval of anything else.
            inspection_interval_days: form.is_psa ? 365 : null,
            hidden: false,
            tags: [],
          },
        }),
      );
      // The product stands even if its manual is refused: the pieces come next.
      if (manual)
        await postMultipart(`/api/material/types/${created.id}/manual`, { manual }).catch((e) =>
          toast.error(`Die Anleitung fehlt: ${errorText(e)}`),
        );
      return created;
    },
    {
      invalidate: [MATERIAL],
      onSuccess: (t) => setTypeId(String(t.id)),
      onError: (e) => toast.error(errorText(e)),
    },
  );
  const chosen = (types.data ?? []).find((t) => String(t.id) === typeId);
  if (chosen) return <AddPartsModal type={chosen} onClose={onClose} />;
  if (creatingNew)
    return (
      <Modal title="Produkt anlegen" onClose={onClose}>
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            if (missing.length === 0) create.mutate(undefined);
          }}
        >
          <p className="muted small">Felder mit * sind Pflicht, alle anderen freiwillig.</p>
          <Field label="Produktname *">
            <input value={form.name} onChange={(e) => set("name")(e.target.value)} />
          </Field>
          <Field label="Hersteller">
            <SuggestInput
              value={form.manufacturer}
              onChange={set("manufacturer")}
              suggestions={known((t) => t.manufacturer)}
            />
          </Field>
          <Field label="Produktgruppe">
            <SuggestInput
              value={form.product_group}
              onChange={set("product_group")}
              suggestions={known((t) => t.product_group)}
            />
          </Field>
          <Field label="Artikelnummer">
            <input value={form.article_number} onChange={(e) => set("article_number")(e.target.value)} />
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
          <Field label={form.is_psa ? "Gebrauchsanleitung (PDF) *" : "Gebrauchsanleitung (PDF)"}>
            <input
              type="file"
              accept="application/pdf"
              onChange={(e) => setManual(e.target.files?.[0])}
            />
          </Field>
          {form.is_psa && (
            <Field label="Nutzungsdauer (Jahre) *">
              <input
                type="number"
                min={1}
                step={1}
                value={form.usage_years}
                onChange={(e) => set("usage_years")(e.target.value)}
              />
            </Field>
          )}
          {missing.length > 0 && form.name.trim() && (
            <p className="muted small">Für PSA fehlt noch {missing.join(" und ")}.</p>
          )}
          <p className="muted small">Danach legst du die Teile dieses Produkts an.</p>
          <ModalActions>
            <Button type="submit" busy={create.isPending} disabled={missing.length > 0}>
              Produkt anlegen
            </Button>
            <Button variant="ghost" onClick={() => setCreatingNew(false)}>
              Zurück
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
                options={rows
                  .map((t) => ({
                    value: t.id,
                    // Two products may share a name; manufacturer and article number tell them apart.
                    label: [t.manufacturer, t.name, t.article_number]
                      .map((part) => part.trim())
                      .filter(Boolean)
                      .join(" · "),
                  }))
                  .sort((a, b) => a.label.localeCompare(b.label, "de"))}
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
