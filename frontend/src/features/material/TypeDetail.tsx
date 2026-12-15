import { Fragment, useId, useState } from "react";
import { keepPreviousData, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";

import { ApiError, client, unwrap } from "../../api/http";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { useGroups } from "../../api/queries";
import {
  Badge,
  Button,
  DataTable,
  EditableDetail,
  euro,
  Field,
  Menu,
  Modal,
  MultiSelect,
  PageHeader,
  QueryBoundary,
  Select,
  Tabs,
  useConfirmDialog,
  useToast,
  type DetailRow,
} from "../../components/ui";
import { useCart, WithCart } from "./cart";
import {
  BASE,
  DeficitModal,
  errorText,
  MATERIAL,
  mediaUrl,
  ModalActions,
  type PartBrief,
  PartStatus,
  period,
  PhotoFrame,
  postMultipart,
  productLabel,
  type ProductTypeOut,
  ReservationStatus,
  type SetEntryOut,
  setTypes,
  type SizeOut,
  useLocations,
  useMaterialRoles,
  useTags,
  Whereabouts,
} from "./shared";

export function TypeDetailPage() {
  const { id } = useParams();
  const typeId = Number(id);
  const cart = useCart();
  const query = useApiQuery(
    ["material", "types", typeId, cart.start, cart.end],
    () =>
      unwrap(
        client.GET("/api/material/types/{type_id}", {
          params: { path: { type_id: typeId }, query: { start: cart.start, end: cart.end, mine: true } },
        }),
      ),
    // A new period keeps the page in place while its availability loads.
    { placeholderData: keepPreviousData },
  );
  return (
    <>
      {query.data === undefined && (
        <PageHeader breadcrumbs={[{ label: "Material", to: BASE }, { label: "…" }]} />
      )}
      <QueryBoundary query={query}>{(t) => <TypeDetailBody key={t.id} type={t} />}</QueryBoundary>
    </>
  );
}

type TypeForm = {
  name: string;
  manufacturer: string;
  product_group: string;
  description: string;
  is_psa: boolean;
  article_number: string;
  usage_years: string;
  inspection_interval_days: string;
  daily_rate: string;
  tags: number[];
};

function toForm(t: ProductTypeOut): TypeForm {
  return {
    name: t.name,
    manufacturer: t.manufacturer,
    product_group: t.product_group,
    description: t.description,
    is_psa: t.is_psa,
    article_number: t.article_number,
    usage_years: t.usage_years?.toString() ?? "",
    // Offered when the type is made PSA.
    inspection_interval_days: String(t.inspection_interval_days ?? 365),
    daily_rate: t.daily_rate?.toString() ?? "",
    tags: t.tags.map((tag) => tag.id),
  };
}

function fromForm(f: TypeForm) {
  return {
    ...f,
    usage_years: f.usage_years ? Number(f.usage_years) : null,
    // Only PSA is inspected: other types have no interval.
    inspection_interval_days: f.is_psa ? Number(f.inspection_interval_days) || 365 : null,
    daily_rate: f.daily_rate || null,
  };
}

function TypeDetailBody({ type }: { type: ProductTypeOut }) {
  const roles = useMaterialRoles();
  const cart = useCart();
  const toast = useToast();
  const confirm = useConfirmDialog();
  const navigate = useNavigate();
  const tags = useTags();
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<TypeForm>(() => toForm(type));
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [manual, setManual] = useState<File | undefined>();
  const [adding, setAdding] = useState(false);
  const [deficit, setDeficit] = useState(false);
  const [sizeEditing, setSizeEditing] = useState<SizeOut | "new" | null>(null);
  const [entryEditing, setEntryEditing] = useState<SetEntryOut | "new" | null>(null);
  const formId = useId();

  // Saving sends the fields, then the manual if one was chosen in the form.
  const save = useApiMutation(
    async (body: TypeForm) => {
      await unwrap(
        client.PATCH("/api/material/types/{type_id}", {
          params: { path: { type_id: type.id } },
          body: fromForm(body),
        }),
      );
      if (manual) await postMultipart(`/api/material/types/${type.id}/manual`, { manual });
    },
    {
      invalidate: [MATERIAL],
      onSuccess: () => {
        toast.success("Gespeichert.");
        setManual(undefined);
        setEditing(false);
      },
      onError: (e) => {
        if (e instanceof ApiError) setErrors(e.fieldErrors);
        toast.error(errorText(e));
      },
    },
  );
  const remove = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/material/types/{type_id}", { params: { path: { type_id: type.id } } }),
      ),
    {
      invalidate: [MATERIAL],
      onSuccess: () => {
        toast.success("Produkt gelöscht.");
        navigate(BASE);
      },
      onError: (e) => toast.error(errorText(e)),
    },
  );

  const set = (patch: Partial<TypeForm>) => setForm({ ...form, ...patch });
  const text = (field: keyof TypeForm, label: string, value: string, inputType = "text"): DetailRow => ({
    label,
    field,
    value: value || "—",
    edit: (
      <input
        type={inputType}
        value={form[field] as string}
        onChange={(e) => set({ [field]: e.target.value } as Partial<TypeForm>)}
      />
    ),
  });
  const rows: DetailRow[] = [
    text("name", "Produktname", type.name),
    text("manufacturer", "Hersteller", type.manufacturer),
    text("product_group", "Produktgruppe", type.product_group),
    {
      label: "Beschreibung",
      field: "description",
      value: type.description || "—",
      edit: (
        <textarea rows={3} value={form.description} onChange={(e) => set({ description: e.target.value })} />
      ),
    },
    {
      label: "PSA",
      field: "is_psa",
      value: type.is_psa ? "ja" : "nein",
      edit: (
        <label className="inline-check">
          <input type="checkbox" checked={form.is_psa} onChange={(e) => set({ is_psa: e.target.checked })} />
          persönliche Schutzausrüstung
        </label>
      ),
    },
    text("article_number", "Artikelnummer", type.article_number),
    text("usage_years", "Nutzungsdauer (Jahre)", type.usage_years?.toString() ?? "", "number"),
    ...((editing ? form.is_psa : type.is_psa)
      ? [
          text(
            "inspection_interval_days",
            "Prüfintervall (Tage)",
            type.inspection_interval_days?.toString() ?? "",
            "number",
          ),
        ]
      : []),
    text("daily_rate", "Tagessatz", type.daily_rate ? euro(Number(type.daily_rate)) : "", "number"),
    {
      label: "Tags",
      field: "tags",
      value: type.tags.length ? type.tags.map((t) => t.name).join(", ") : "—",
      edit: (
        <MultiSelect
          options={(tags.data ?? []).map((t) => ({ value: t.id, label: t.name }))}
          selected={form.tags}
          onChange={(ids) => set({ tags: ids })}
        />
      ),
    },
    {
      label: "Gebrauchsanleitung",
      field: "manual",
      value: type.manual ? (
        <a href={mediaUrl(type.manual)} target="_blank" rel="noreferrer">
          öffnen
        </a>
      ) : (
        "—"
      ),
      edit: (
        <input
          type="file"
          accept="application/pdf"
          aria-label="Gebrauchsanleitung (PDF)"
          onChange={(e) => setManual(e.target.files?.[0])}
        />
      ),
    },
    ...(type.in_sets.length > 0
      ? [
          {
            label: "Teil von",
            value: (
              <span>
                {type.in_sets.map((s, i) => (
                  <Fragment key={s.id}>
                    {i > 0 && ", "}
                    <Link to={`${BASE}/types/${s.id}`}>{s.name}</Link>
                  </Fragment>
                ))}
              </span>
            ),
          },
        ]
      : []),
  ];

  const overview = (
    <div className="material-detail">
      <PhotoFrame
        src={type.photo}
        title={type.name}
        path={editing ? `/api/material/types/${type.id}/photo` : undefined}
      />
      <EditableDetail rows={rows} editing={editing} errors={errors} />
    </div>
  );

  // A set is made of other types; a type without pieces or sizes of its own may
  // become one, unless it belongs to a set itself.
  const isSet = type.set_entries.length > 0;
  const empty = type.sizes.length === 0 && type.parts?.length === 0;
  const setShown = isSet || (roles.inventory && empty && type.in_sets.length === 0);
  const sized = !isSet && (type.sizes.length > 0 || type.parts?.length === 0);
  const entries = (
    <section className="inline-section">
      <div className="inline-head">
        <h3 className="fieldset-title">Satz</h3>
        {roles.inventory && (
          <Button variant="ghost" onClick={() => setEntryEditing("new")}>
            Produkt hinzufügen
          </Button>
        )}
      </div>
      <p className="muted small">
        Ein Satz besteht aus Teilen anderer Produkte. Wer ihn in den Korb legt, bekommt sie alle; jedes
        Teil lässt sich weiter auch einzeln ausleihen.
      </p>
      <DataTable
        rows={type.set_entries}
        rowKey={(e) => e.id}
        onRowClick={roles.inventory ? (e) => setEntryEditing(e) : undefined}
        empty="Noch kein Satz: füge die Produkte hinzu, aus denen er besteht."
        columns={[
          {
            header: "Produkt",
            cell: (e) => (
              <Link to={`${BASE}/types/${e.product_type.id}`} onClick={(ev) => ev.stopPropagation()}>
                {e.product_type.name}
              </Link>
            ),
          },
          { header: "Im Satz", cell: (e) => e.per_set },
          { header: "Frei", cell: (e) => e.available },
        ]}
      />
    </section>
  );
  const sizes = (
    <section className="inline-section">
      <div className="inline-head">
        <h3 className="fieldset-title">Größen</h3>
        {roles.inventory && (
          <Button variant="ghost" onClick={() => setSizeEditing("new")}>
            Größe hinzufügen
          </Button>
        )}
      </div>
      <DataTable
        rows={type.sizes}
        rowKey={(s) => s.id}
        onRowClick={roles.inventory ? (s) => setSizeEditing(s) : undefined}
        empty="Keine Größen: die Teile dieses Produkts haben eigene IDs."
        columns={[
          { header: "Größe", cell: (s) => s.name },
          { header: "Frei", cell: (s) => `${s.available} / ${s.quantity}` },
          { header: "Im Satz", cell: (s) => s.per_set || "—" },
          { header: "Gehört", cell: (s) => s.group?.name ?? "Sektion" },
          {
            header: "",
            className: "inline-actions",
            cell: (s) => (
              <Button
                variant="ghost"
                disabled={s.available === 0}
                aria-label={`${type.name} ${s.name} in den Korb`}
                onClick={(e) => {
                  e.stopPropagation();
                  cart.addSizes(type.name, [{ id: s.id, name: s.name, quantity: 1 }]);
                  toast.success(`${type.name} ${s.name} im Korb.`);
                }}
              >
                + Korb
              </Button>
            ),
          },
        ]}
      />
    </section>
  );

  const availability = (
    <div className="page-stack">
      <p>
        Im gewählten Zeitraum ({period(cart.start, cart.end)}) sind <strong>{type.available}</strong>{" "}
        von {type.total} {isSet ? "Sätzen " : ""}frei.
      </p>
      <DataTable
        rows={type.groups}
        rowKey={(g) => String(g.id)}
        empty="Nichts frei."
        columns={[
          { header: "Gehört", cell: (g) => g.name || "Sektion" },
          { header: "Frei", cell: (g) => g.available },
          {
            header: "",
            cell: (g) => (g.needs_approval ? <Badge tone="warning">mit Freigabe</Badge> : null),
          },
        ]}
      />
    </div>
  );

  const calendar = (
    <DataTable
      rows={type.calendar}
      rowKey={(c) => `${c.start}-${c.end}-${c.borrower?.id}`}
      empty="Keine Reservierungen."
      columns={[
        { header: "Zeitraum", cell: (c) => period(c.start, c.end) },
        { header: "Anzahl", cell: (c) => c.count },
        { header: "Für", cell: (c) => c.borrower?.name ?? "—" },
        { header: "Status", cell: (c) => <ReservationStatus status={c.status} /> },
      ]}
    />
  );

  const tabs = [
    { id: "overview", label: "Übersicht", content: overview },
    ...(setShown ? [{ id: "set", label: `Satz (${type.set_entries.length})`, content: entries }] : []),
    ...(sized ? [{ id: "sizes", label: `Größen (${type.sizes.length})`, content: sizes }] : []),
    { id: "availability", label: "Verfügbarkeit", content: availability },
    // A set has no pieces of its own to be booked; its types show theirs.
    ...(isSet ? [] : [{ id: "calendar", label: "Belegung", content: calendar }]),
  ];
  // Retired pieces are out of the stock but still on record; they are listed
  // apart, and deleting the type deletes them too.
  const retired = type.retired_parts ?? [];
  const partColumns = [
    { header: "ID", cell: (p: PartBrief) => <span className="mono">{p.label}</span> },
    { header: "Gruppe", cell: (p: PartBrief) => p.group?.name ?? "Sektion" },
    { header: "Wo", cell: (p: PartBrief) => <Whereabouts part={p} /> },
    { header: "Status", cell: (p: PartBrief) => <PartStatus status={p.status} /> },
  ];
  if (type.parts && type.sizes.length === 0 && !isSet) {
    tabs.push({
      id: "parts",
      label: `Teile (${type.parts.length})`,
      content: (
        <>
          <DataTable
            rows={type.parts}
            rowKey={(p) => p.id}
            onRowClick={(p) => navigate(`${BASE}/parts/${p.id}`)}
            empty="Noch keine Teile."
            columns={partColumns}
          />
          {retired.length > 0 && (
            <section className="inline-section">
              <h3 className="fieldset-title">Ausgesondert ({retired.length})</h3>
              <DataTable
                rows={retired}
                rowKey={(p) => p.id}
                onRowClick={(p) => navigate(`${BASE}/parts/${p.id}`)}
                columns={partColumns}
              />
            </section>
          )}
        </>
      ),
    });
  }

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: "Material", to: BASE }, { label: type.name }]}
        actions={
          editing ? (
            <Fragment key="edit">
              <Button variant="ghost" onClick={() => setEditing(false)}>
                Abbrechen
              </Button>
              <Button type="submit" form={formId} busy={save.isPending}>
                Speichern
              </Button>
            </Fragment>
          ) : (
            <Fragment key="view">
              <Button variant="ghost" onClick={() => history.back()}>
                Zurück
              </Button>
              <Menu label="Aktionen">
                <Button variant="ghost" onClick={() => setDeficit(true)}>
                  Defizit melden
                </Button>
                {roles.inventory && (
                  <Button
                    variant="ghost"
                    onClick={() => {
                      setForm(toForm(type));
                      setErrors({});
                      setManual(undefined);
                      setEditing(true);
                    }}
                  >
                    Bearbeiten
                  </Button>
                )}
                {roles.inventory && type.sizes.length === 0 && !isSet && (
                  <Button variant="ghost" onClick={() => setAdding(true)}>
                    Teile hinzufügen
                  </Button>
                )}
                {roles.inventory && (
                  <Button
                    variant="danger"
                    onClick={async () => {
                      const message =
                        retired.length === 0
                          ? "Produkt löschen?"
                          : `Produkt löschen? ${
                              retired.length === 1
                                ? "Das ausgesonderte Teil wird"
                                : `Die ${retired.length} ausgesonderten Teile werden`
                            } mit ihm gelöscht, samt Prüfungen und Ausleihen.`;
                      if (await confirm({ message, danger: true, confirmLabel: "Löschen" }))
                        remove.mutate(undefined);
                    }}
                  >
                    Löschen
                  </Button>
                )}
              </Menu>
              {type.sets !== null ? (
                <Button
                  disabled={type.sets === 0}
                  onClick={() => {
                    if (isSet) cart.addSet(type.name, setTypes(type));
                    else
                      cart.addSizes(
                        type.name,
                        type.sizes.map((s) => ({ id: s.id, name: s.name, quantity: s.per_set })),
                      );
                    toast.success(`Ein Satz ${type.name} im Korb.`);
                  }}
                >
                  Satz in den Korb
                </Button>
              ) : (
                <Button
                  disabled={type.total === 0}
                  onClick={() => {
                    cart.addType({ id: type.id, name: type.name });
                    toast.success(`${type.name} im Korb.`);
                  }}
                >
                  In den Korb
                </Button>
              )}
            </Fragment>
          )
        }
      />
      {/* The cart sits beside the form, not in it: Enter in its fields does not save the type. */}
      <WithCart>
        <form
          id={formId}
          onSubmit={(e) => {
            e.preventDefault();
            setErrors({});
            save.mutate(form);
          }}
        >
          <Tabs tabs={tabs} />
        </form>
      </WithCart>
      {deficit && (
        <DeficitModal productType={type} start={cart.start} end={cart.end} onClose={() => setDeficit(false)} />
      )}
      {adding && <AddPartsModal type={type} onClose={() => setAdding(false)} />}
      {sizeEditing && (
        <SizeModal
          typeId={type.id}
          size={sizeEditing === "new" ? null : sizeEditing}
          next={type.sizes.length + 1}
          onClose={() => setSizeEditing(null)}
        />
      )}
      {entryEditing && (
        <SetEntryModal
          type={type}
          entry={entryEditing === "new" ? null : entryEditing}
          onClose={() => setEntryEditing(null)}
        />
      )}
    </>
  );
}

/** Add a type to a set, or change how many of it go into one set. */
export function SetEntryModal({
  type,
  entry,
  onClose,
}: {
  type: Pick<ProductTypeOut, "id" | "name" | "set_entries">;
  entry: SetEntryOut | null;
  onClose: () => void;
}) {
  const toast = useToast();
  const confirm = useConfirmDialog();
  const [productType, setProductType] = useState("");
  const [perSet, setPerSet] = useState(String(entry?.per_set ?? 1));
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const types = useApiQuery(["material", "types", "set-candidates"], () =>
    unwrap(client.GET("/api/material/types")),
  );
  // Sets are not nested, a type is in a set once, and its pieces have IDs: a set
  // is reserved as pieces, which a type kept by size has not.
  const taken = new Set([type.id, ...type.set_entries.map((e) => e.product_type.id)]);
  const options = (types.data ?? [])
    .filter((t) => !taken.has(t.id) && t.set_entries.length === 0 && t.sizes.length === 0)
    .map((t) => ({ value: t.id, label: productLabel(t) }));
  const save = useApiMutation(
    () =>
      entry
        ? unwrap(
            client.PATCH("/api/material/set-entries/{entry_id}", {
              params: { path: { entry_id: entry.id } },
              body: { per_set: Number(perSet) || 0 },
            }),
          )
        : unwrap(
            client.POST("/api/material/types/{type_id}/set-entries", {
              params: { path: { type_id: type.id } },
              body: {
                product_type: Number(productType),
                per_set: Number(perSet) || 0,
                position: type.set_entries.length + 1,
              },
            }),
          ),
    {
      invalidate: [MATERIAL],
      onSuccess: () => {
        toast.success("Gespeichert.");
        onClose();
      },
      onError: (e) => {
        if (e instanceof ApiError) setErrors(e.fieldErrors);
        toast.error(errorText(e));
      },
    },
  );
  const remove = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/material/set-entries/{entry_id}", {
          params: { path: { entry_id: entry!.id } },
        }),
      ),
    {
      invalidate: [MATERIAL],
      onSuccess: () => {
        toast.success("Aus dem Satz genommen.");
        onClose();
      },
      onError: (e) => toast.error(errorText(e)),
    },
  );
  return (
    <Modal
      title={entry ? `${entry.product_type.name} im Satz ${type.name}` : `${type.name}: Produkt hinzufügen`}
      onClose={onClose}
      size="sm"
    >
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          setErrors({});
          if (!entry && !productType) {
            toast.error("Wähle ein Produkt.");
            return;
          }
          save.mutate(undefined);
        }}
      >
        {!entry && (
          <Field label="Produkt">
            <Select value={productType} onChange={setProductType} options={options} />
            {errors.product_type && <div className="field-error">{errors.product_type.join(" ")}</div>}
          </Field>
        )}
        <Field label="Im Satz">
          <input type="number" min={1} value={perSet} onChange={(e) => setPerSet(e.target.value)} />
          {errors.per_set && <div className="field-error">{errors.per_set.join(" ")}</div>}
        </Field>
        <ModalActions>
          <Button type="submit" busy={save.isPending}>
            Speichern
          </Button>
          {entry && (
            <Button
              variant="danger"
              busy={remove.isPending}
              onClick={async () => {
                if (
                  await confirm({
                    message: `${entry.product_type.name} aus dem Satz nehmen?`,
                    danger: true,
                    confirmLabel: "Herausnehmen",
                  })
                )
                  remove.mutate(undefined);
              }}
            >
              Herausnehmen
            </Button>
          )}
          <Button variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}

type PartRow = {
  key: number;
  psa_id: string;
  serial_number: string;
  manufactured_on: string;
  buy_date: string;
  group: string;
  home_location: string;
};

const BLANK_ROW: Omit<PartRow, "key"> = {
  psa_id: "",
  serial_number: "",
  manufactured_on: "",
  buy_date: "",
  group: "",
  home_location: "",
};

/** Why one row could not be created, and how many pieces the rows before it made. */
class RowFailed extends Error {
  constructor(
    readonly key: number,
    readonly made: number,
    readonly done: number[],
    readonly cause: unknown,
  ) {
    super(errorText(cause));
  }
}

/**
 * Add pieces of a type, one table row each. A new row takes over everything of
 * the row before it but the ID and the serial number.
 */
export function AddPartsModal({
  type,
  onClose,
}: {
  type: Pick<ProductTypeOut, "id" | "name" | "is_psa">;
  onClose: () => void;
}) {
  const toast = useToast();
  const qc = useQueryClient();
  const groups = useGroups();
  const locations = useLocations();
  const [rows, setRows] = useState<PartRow[]>([{ key: 1, ...BLANK_ROW }]);
  // Per row key, the messages per field; a field's own go when it is changed.
  const [errors, setErrors] = useState<Record<number, Record<string, string[]>>>({});
  // A message's id, so its field can point at it.
  const errorsId = useId();
  const errorId = (key: number, field: string) => `${errorsId}-${key}-${field}`;
  const change = (key: number, field: keyof PartRow, value: string) => {
    setRows((rs) => rs.map((r) => (r.key === key ? { ...r, [field]: value } : r)));
    setErrors((all) => {
      if (!all[key]?.[field]) return all;
      const { [field]: _gone, ...rest } = all[key];
      return { ...all, [key]: rest };
    });
  };
  const addRow = () =>
    setRows((rs) => {
      const last = rs[rs.length - 1];
      return [...rs, { ...last, key: last.key + 1, psa_id: "", serial_number: "" }];
    });
  const removeRow = (key: number) => setRows((rs) => rs.filter((r) => r.key !== key));
  const idLabel = type.is_psa ? "PSA-ID" : "ID";

  // What the server would refuse, found before anything is sent: PSA needs an
  // ID and a manufacturing date, and no two rows may share an ID.
  const check = () => {
    const found: Record<number, Record<string, string[]>> = {};
    const add = (key: number, field: string, text: string) => {
      found[key] = { ...found[key], [field]: [...(found[key]?.[field] ?? []), text] };
    };
    const seen = new Map<string, number>();
    rows.forEach((row, i) => {
      if (type.is_psa && !row.psa_id.trim()) add(row.key, "psa_id", "Pflichtfeld.");
      if (type.is_psa && !row.manufactured_on) add(row.key, "manufactured_on", "Pflichtfeld.");
      const id = row.psa_id.trim().toLowerCase();
      if (!id) return;
      const first = seen.get(id);
      if (first === undefined) seen.set(id, i + 1);
      else add(row.key, "psa_id", `steht schon in Zeile ${first}.`);
    });
    return found;
  };

  // One request per row, in order. A refused row stops the rest; the rows
  // before it are made and leave the table, so a second try does not repeat them.
  const mutation = useApiMutation(
    async () => {
      let made = 0;
      const done: number[] = [];
      for (const row of rows) {
        try {
          const parts = await unwrap(
            client.POST("/api/material/parts", {
              body: {
                product_type: type.id,
                count: 1,
                group: row.group ? Number(row.group) : null,
                home_location: row.home_location ? Number(row.home_location) : null,
                psa_id: row.psa_id.trim() || null,
                serial_number: row.serial_number,
                manufactured_on: row.manufactured_on || null,
                buy_date: row.buy_date || null,
                note: "",
                parent: null,
              },
            }),
          );
          made += parts.length;
          done.push(row.key);
        } catch (e) {
          throw new RowFailed(row.key, made, done, e);
        }
      }
      return made;
    },
    {
      invalidate: [MATERIAL],
      onSuccess: (made) => {
        toast.success(made === 1 ? "Teil angelegt." : `${made} Teile angelegt.`);
        onClose();
      },
      onError: (e) => {
        if (!(e instanceof RowFailed)) return toast.error(errorText(e));
        if (e.made > 0) {
          qc.invalidateQueries({ queryKey: MATERIAL });
          setRows((rs) => rs.filter((r) => !e.done.includes(r.key)));
        }
        setErrors({ [e.key]: e.cause instanceof ApiError ? e.cause.fieldErrors : {} });
        toast.error(
          e.made > 0
            ? `${e.made === 1 ? "1 Teil" : `${e.made} Teile`} angelegt, dann abgelehnt: ${e.message}`
            : e.message,
        );
      },
    },
  );

  // Pieces of any product may carry an ID; PSA needs one, and its manufacturing date.
  const columns: { field: "psa_id" | "serial_number" | "manufactured_on" | "buy_date"; label: string; required: boolean }[] = [
    { field: "psa_id", label: idLabel, required: type.is_psa },
    { field: "serial_number", label: "Seriennummer", required: false },
    { field: "manufactured_on", label: "Herstellungsdatum", required: type.is_psa },
    { field: "buy_date", label: "Kaufdatum", required: false },
  ];
  const labelOf = (field: string) => columns.find((c) => c.field === field)?.label;
  const kind = { manufactured_on: "date", buy_date: "date" } as Record<string, string>;
  return (
    <Modal
      size="lg"
      title={`${type.name}: Teile hinzufügen`}
      onClose={onClose}
    >
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          const found = check();
          setErrors(found);
          if (Object.keys(found).length > 0) {
            toast.error("Bitte die markierten Felder prüfen. Es wurde nichts angelegt.");
            return;
          }
          mutation.mutate(undefined);
        }}
      >
        <p className="muted small">
          {type.is_psa
            ? "Felder mit * sind Pflicht, alle anderen freiwillig."
            : "Alle Felder sind freiwillig."}
        </p>
        <div className="table-wrap">
          <table className="data-table parts-entry">
            <thead>
              <tr>
                {columns.map((c) => (
                  <th key={c.field}>
                    {c.label}
                    {c.required && <span className="required-mark"> *</span>}
                  </th>
                ))}
                <th>Gehört</th>
                <th>Stammort</th>
                <th aria-label="Zeile entfernen" />
              </tr>
            </thead>
            <tbody>
              {rows.map((row, i) => {
                const n = i + 1;
                const rowErrors = errors[row.key] ?? {};
                const messages = Object.entries(rowErrors).map(([field, texts]) => ({
                  field,
                  texts: texts.map((t) => (labelOf(field) ? `${labelOf(field)}: ${t}` : t)),
                }));
                return (
                  <Fragment key={row.key}>
                    <tr className={messages.length > 0 ? "has-error" : undefined}>
                      {columns.map(({ field, label, required }) => (
                        <td key={field}>
                          <input
                            aria-label={`${label} ${n}`}
                            aria-required={required || undefined}
                            aria-invalid={rowErrors[field] ? true : undefined}
                            aria-describedby={rowErrors[field] ? errorId(row.key, field) : undefined}
                            type={kind[field] ?? "text"}
                            value={row[field]}
                            onChange={(e) => change(row.key, field, e.target.value)}
                          />
                        </td>
                      ))}
                      <td>
                        <label>
                          <span className="sr-only">Gehört {n}</span>
                          <Select
                            value={row.group}
                            onChange={(v) => change(row.key, "group", v)}
                            allowEmpty
                            emptyLabel="der Sektion"
                            placeholder="der Sektion"
                            options={(groups.data ?? []).map((g) => ({ value: g.id, label: g.name }))}
                          />
                        </label>
                      </td>
                      <td>
                        <label>
                          <span className="sr-only">Stammort {n}</span>
                          <Select
                            value={row.home_location}
                            onChange={(v) => change(row.key, "home_location", v)}
                            allowEmpty
                            options={(locations.data ?? []).map((l) => ({ value: l.id, label: l.name }))}
                          />
                        </label>
                      </td>
                      <td>
                        {rows.length > 1 && (
                          <button
                            type="button"
                            className="btn ghost icon"
                            aria-label={`Zeile ${n} entfernen`}
                            onClick={() => removeRow(row.key)}
                          >
                            ×
                          </button>
                        )}
                      </td>
                    </tr>
                    {messages.length > 0 && (
                      <tr>
                        <td colSpan={columns.length + 3}>
                          {/* Read out when it appears, and again with the field it is about.
                              The role sits inside the cell, which keeps its own. */}
                          <div role="alert">
                            {messages.map(({ field, texts }) => (
                              <div key={field} id={errorId(row.key, field)}>
                                {texts.map((t) => (
                                  <div key={t} className="field-error">
                                    {t}
                                  </div>
                                ))}
                              </div>
                            ))}
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
        <div>
          <Button variant="ghost" onClick={addRow}>
            + Zeile
          </Button>
          <p className="muted small">
            Eine neue Zeile übernimmt alles bis auf {idLabel} und Seriennummer.
          </p>
        </div>
        <ModalActions>
          <Button type="submit" busy={mutation.isPending}>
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

/** Add or edit a size: its name, stock, how many go into a set, owner and place. */
function SizeModal({
  typeId,
  size,
  next,
  onClose,
}: {
  typeId: number;
  size: SizeOut | null;
  /** The position a new size takes. */
  next: number;
  onClose: () => void;
}) {
  const toast = useToast();
  const confirm = useConfirmDialog();
  const groups = useGroups();
  const locations = useLocations();
  const [form, setForm] = useState({
    name: size?.name ?? "",
    quantity: String(size?.quantity ?? 1),
    per_set: String(size?.per_set ?? 1),
    group: size?.group ? String(size.group.id) : "",
    location: size?.location ? String(size.location.id) : "",
  });
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const body = () => ({
    name: form.name,
    quantity: Number(form.quantity) || 0,
    per_set: Number(form.per_set) || 0,
    group: form.group ? Number(form.group) : null,
    location: form.location ? Number(form.location) : null,
  });
  const save = useApiMutation(
    () =>
      size
        ? unwrap(
            client.PATCH("/api/material/sizes/{size_id}", {
              params: { path: { size_id: size.id } },
              body: body(),
            }),
          )
        : unwrap(
            client.POST("/api/material/types/{type_id}/sizes", {
              params: { path: { type_id: typeId } },
              body: { ...body(), position: next },
            }),
          ),
    {
      invalidate: [MATERIAL],
      onSuccess: () => {
        toast.success("Gespeichert.");
        onClose();
      },
      onError: (e) => {
        if (e instanceof ApiError) setErrors(e.fieldErrors);
        toast.error(errorText(e));
      },
    },
  );
  const remove = useApiMutation(
    () =>
      unwrap(client.DELETE("/api/material/sizes/{size_id}", { params: { path: { size_id: size!.id } } })),
    {
      invalidate: [MATERIAL],
      onSuccess: () => {
        toast.success("Größe gelöscht.");
        onClose();
      },
      onError: (e) => toast.error(errorText(e)),
    },
  );
  const input = (key: "name" | "quantity" | "per_set", label: string, inputType = "text") => (
    <Field label={label}>
      <input
        type={inputType}
        min={inputType === "number" ? 0 : undefined}
        value={form[key]}
        onChange={(e) => setForm({ ...form, [key]: e.target.value })}
        required={key === "name"}
      />
      {errors[key] && <div className="field-error">{errors[key].join(" ")}</div>}
    </Field>
  );
  return (
    <Modal title={size ? `Größe ${size.name}` : "Neue Größe"} onClose={onClose} size="sm">
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          setErrors({});
          save.mutate(undefined);
        }}
      >
        {input("name", "Größe")}
        <div className="field-pair">
          {input("quantity", "Bestand", "number")}
          {input("per_set", "Davon im Satz", "number")}
        </div>
        <Field label="Gehört">
          <Select
            value={form.group}
            onChange={(v) => setForm({ ...form, group: v })}
            allowEmpty
            emptyLabel="der Sektion"
            placeholder="der Sektion"
            options={(groups.data ?? []).map((g) => ({ value: g.id, label: g.name }))}
          />
        </Field>
        <Field label="Ort">
          <Select
            value={form.location}
            onChange={(v) => setForm({ ...form, location: v })}
            allowEmpty
            options={(locations.data ?? []).map((l) => ({ value: l.id, label: l.name }))}
          />
        </Field>
        <ModalActions>
          <Button type="submit" busy={save.isPending}>
            Speichern
          </Button>
          {size && (
            <Button
              variant="danger"
              busy={remove.isPending}
              onClick={async () => {
                if (await confirm({ message: "Größe löschen?", danger: true, confirmLabel: "Löschen" }))
                  remove.mutate(undefined);
              }}
            >
              Löschen
            </Button>
          )}
          <Button variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
        </ModalActions>
      </form>
    </Modal>
  );
}
