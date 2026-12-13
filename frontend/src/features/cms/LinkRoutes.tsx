import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { API_BASE } from "../../api/client";
import { ApiError, client, unwrap } from "../../api/http";
import { getToken } from "../../auth";
import { usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import {
  Badge,
  Button,
  DataTable,
  EditableDetail,
  Field,
  Modal,
  PageHeader,
  QueryBoundary,
  useConfirmDialog,
  useToast,
  type Crumb,
  type DetailRow,
} from "../../components/ui";
import type { components } from "../../api/schema";

type LinkBrief = components["schemas"]["LinkBrief"];
type LinkOut = components["schemas"]["LinkOut"];
type LinkIn = components["schemas"]["LinkIn"];

const emptyLink: LinkIn = { title: "", description: "", url: "", visible: true };

function LinkFormFields({
  form,
  onChange,
  errors = {},
}: {
  form: LinkIn;
  onChange: (patch: Partial<LinkIn>) => void;
  errors?: Record<string, string[]>;
}) {
  return (
    <>
      <Field label="Titel">
        <input value={form.title} onChange={(e) => onChange({ title: e.target.value })} />
        {errors.title && <div className="field-error">{errors.title.join(" ")}</div>}
      </Field>
      <Field label="URL">
        <input value={form.url} onChange={(e) => onChange({ url: e.target.value })} required />
        {errors.url && <div className="field-error">{errors.url.join(" ")}</div>}
      </Field>
      <Field label="Beschreibung">
        <textarea
          value={form.description}
          onChange={(e) => onChange({ description: e.target.value })}
          rows={4}
        />
        {errors.description && <div className="field-error">{errors.description.join(" ")}</div>}
      </Field>
      <Field label="Sichtbar">
        <input
          type="checkbox"
          checked={form.visible}
          onChange={(e) => onChange({ visible: e.target.checked })}
        />
        {errors.visible && <div className="field-error">{errors.visible.join(" ")}</div>}
      </Field>
    </>
  );
}

export function LinksList() {
  const { can } = usePermissions();
  const navigate = useNavigate();
  const toast = useToast();
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<LinkIn>(emptyLink);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  // Its own key: the dashboard caches the visible-only list under ["links"],
  // and sharing it would hand one view the other's rows. Prefix matching
  // still lets the mutations' ["links"] invalidate both.
  const query = useApiQuery(["links", { includeHidden: true }], () =>
    unwrap(
      client.GET("/api/startpage/links", { params: { query: { include_hidden: true } } }),
    ),
  );
  const rows = query.data ?? [];

  const create = useApiMutation(
    (body: LinkIn) => unwrap(client.POST("/api/startpage/links", { body })),
    {
      invalidate: [["links"]],
      onSuccess: (created: LinkOut) => {
        toast.success("Link angelegt.");
        setCreating(false);
        navigate(`/kompass/cms/links/${created.id}`);
      },
      onError: (e: Error) => {
        if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
        toast.error(e.message);
      },
    },
  );

  function openCreate() {
    setForm(emptyLink);
    setFieldErrors({});
    setCreating(true);
  }

  const config: ListViewConfig<LinkBrief> = useMemo(
    () => ({
      sort: {
        title: (l) => l.title,
        url: (l) => l.url,
        visible: (l) => l.visible,
      },
      defaultSort: { key: "title", dir: "asc" },
    }),
    [],
  );

  const view = useListView(rows, config);

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Links" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={can("startpage.add_link") && <Button onClick={openCreate}>Neuer Link</Button>}
      />
      {creating && (
        <Modal title="Neuer Link" onClose={() => setCreating(false)}>
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              setFieldErrors({});
              create.mutate(form);
            }}
          >
            <LinkFormFields
              form={form}
              onChange={(patch) => setForm({ ...form, ...patch })}
              errors={fieldErrors}
            />
            <div className="row-actions">
              <Button type="submit" busy={create.isPending}>
                Anlegen
              </Button>
              <Button type="button" variant="ghost" onClick={() => setCreating(false)}>
                Abbrechen
              </Button>
            </div>
          </form>
        </Modal>
      )}
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Keine Links vorhanden.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(l) => l.id}
            onRowClick={(l) => navigate(`/kompass/cms/links/${l.id}`)}
            sort={view.sort}
            onSort={view.toggleSort}
            columns={[
              { header: "Titel", cell: (l) => l.title || "—", sortKey: "title" },
              { header: "URL", cell: (l) => l.url, sortKey: "url" },
              {
                header: "Sichtbar",
                cell: (l) =>
                  l.visible ? <Badge tone="success">Ja</Badge> : <Badge>Nein</Badge>,
                sortKey: "visible",
              },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

export function LinkDetailPage() {
  const { id } = useParams();
  const linkId = Number(id);
  const query = useApiQuery(["links", linkId], () =>
    unwrap(
      client.GET("/api/startpage/links/{link_id}", { params: { path: { link_id: linkId } } }),
    ),
  );

  const crumbs: Crumb[] = [
    { label: "Links", to: "/kompass/cms/links" },
    { label: query.data?.title || "Link" },
  ];

  return (
    <QueryBoundary query={query}>
      {(link: LinkOut) => <LinkDetailBody link={link} crumbs={crumbs} />}
    </QueryBoundary>
  );
}

function draftFromLink(link: LinkOut): LinkIn {
  return {
    title: link.title ?? "",
    description: link.description ?? "",
    url: link.url,
    visible: link.visible,
  };
}

/** Upload / replace a link's icon (multipart, so it bypasses openapi-fetch). */
function useIconUpload(link: LinkOut, onDone: () => void) {
  const toast = useToast();
  return useApiMutation(
    async (f: File) => {
      const fd = new FormData();
      // The endpoint's parameter is `icon`; under any other name the API
      // answers 422 and the icon stays as it was.
      fd.append("icon", f);
      const res = await fetch(`${API_BASE}/api/startpage/links/${link.id}/icon`, {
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
      invalidate: [["links"], ["links", link.id]],
      onSuccess: () => {
        toast.success("Icon hochgeladen.");
        onDone();
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );
}

/** The icon's edit control: the current icon, a file picker and its own upload button. */
function LinkIconEdit({
  link,
  file,
  onFile,
  upload,
}: {
  link: LinkOut;
  file: File | null;
  onFile: (file: File | null) => void;
  upload: ReturnType<typeof useIconUpload>;
}) {
  // Once the picked file is gone (uploaded), the picker lets go of it too, so
  // it does not still name a file that is now the current icon.
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!file && input.current) input.current.value = "";
  }, [file]);
  return (
    <div className="stack">
      {link.icon && (
        <img src={link.icon} alt="Icon" className="link-icon-preview" />
      )}
      <input
        ref={input}
        type="file"
        aria-label="Neues Icon"
        accept="image/jpeg,image/png,image/gif"
        onChange={(e) => onFile(e.target.files?.[0] ?? null)}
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

function LinkDetailBody({ link, crumbs }: { link: LinkOut; crumbs: Crumb[] }) {
  const [editing, setEditing] = useState(false);
  const navigate = useNavigate();
  const toast = useToast();
  const confirm = useConfirmDialog();
  const [form, setForm] = useState<LinkIn>(() => draftFromLink(link));
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const set = (patch: Partial<LinkIn>) => setForm((prev) => ({ ...prev, ...patch }));
  const [iconFile, setIconFile] = useState<File | null>(null);
  const upload = useIconUpload(link, () => setIconFile(null));

  const update = useApiMutation(
    (body: LinkIn) =>
      unwrap(
        client.PUT("/api/startpage/links/{link_id}", {
          params: { path: { link_id: link.id } },
          body,
        }),
      ),
    {
      invalidate: [["links"], ["links", link.id]],
      onSuccess: () => {
        toast.success("Gespeichert.");
        setEditing(false);
        // A picked icon goes up with the rest of the form: on a phone the
        // separate "Hochladen" button is easily scrolled past, and "Speichern"
        // dropped the chosen file without a word. Only once the form is saved,
        // so a refused form does not replace the icon anyway.
        if (iconFile) upload.mutate(iconFile);
      },
      onError: (e: Error) => {
        if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
        toast.error(e.message);
      },
    },
  );

  const remove = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/startpage/links/{link_id}", {
          params: { path: { link_id: link.id } },
        }),
      ),
    {
      invalidate: [["links"]],
      onSuccess: () => {
        toast.success("Link gelöscht.");
        navigate("/kompass/cms/links");
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  function startEditing() {
    setForm(draftFromLink(link));
    setFieldErrors({});
    setIconFile(null);
    setEditing(true);
  }

  const rows: DetailRow[] = [
    {
      label: "Titel",
      field: "title",
      value: link.title || "—",
      edit: <input value={form.title} onChange={(e) => set({ title: e.target.value })} />,
    },
    {
      label: "URL",
      field: "url",
      value: link.url,
      edit: <input value={form.url} onChange={(e) => set({ url: e.target.value })} required />,
    },
    {
      label: "Beschreibung",
      field: "description",
      value: link.description || "—",
      edit: (
        <textarea
          value={form.description}
          onChange={(e) => set({ description: e.target.value })}
          rows={4}
        />
      ),
    },
    {
      label: "Sichtbar",
      field: "visible",
      value: link.visible ? <Badge tone="success">Ja</Badge> : <Badge>Nein</Badge>,
      edit: (
        <input
          type="checkbox"
          checked={form.visible}
          onChange={(e) => set({ visible: e.target.checked })}
        />
      ),
    },
    {
      label: "Icon",
      value: link.icon ? (
        <img src={link.icon} alt="Icon" className="link-icon-preview" />
      ) : (
        "—"
      ),
      edit: <LinkIconEdit link={link} file={iconFile} onFile={setIconFile} upload={upload} />,
    },
  ];

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        update.mutate(form);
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
              <Button type="submit" busy={update.isPending || upload.isPending}>
                Speichern
              </Button>
            </Fragment>
          ) : (
            <Fragment key="view">
              <Button type="button" variant="ghost" onClick={() => history.back()}>
                Zurück
              </Button>
              <Button
                type="button"
                variant="danger"
                busy={remove.isPending}
                onClick={async () => {
                  if (
                    await confirm({
                      message: "Diesen Link wirklich löschen?",
                      danger: true,
                      confirmLabel: "Löschen",
                    })
                  )
                    remove.mutate(undefined);
                }}
              >
                Löschen
              </Button>
              <Button type="button" onClick={startEditing}>
                Bearbeiten
              </Button>
            </Fragment>
          )
        }
      />
      <EditableDetail rows={rows} editing={editing} errors={fieldErrors} />
    </form>
  );
}
