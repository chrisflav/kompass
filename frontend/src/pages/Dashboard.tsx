import { Fragment, useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";

import { mediaUrl } from "../api/client";
import { client, unwrap } from "../api/http";
import { useApiQuery } from "../api/hooks";
import { useGroups } from "../api/queries";
import { useMe, usePermissions } from "../api/me";
import { useSite } from "../api/site";
import { ContourField, KompassMark } from "../components/Contour";
import { Badge, useDocumentTitle, formatDate } from "../components/ui";
import type { components } from "../api/schema";

type GroupOut = components["schemas"]["GroupOut"];
type ExcursionBrief = components["schemas"]["ExcursionBrief"];
type StatementBrief = components["schemas"]["StatementBrief"];
type LinkBrief = components["schemas"]["LinkBrief"];

/** The user manual's start page, built into the backend's static files. */
const DOCUMENTATION_PATH = "/static/docs/user_manual/getstarted.html";

const today = new Date().toLocaleDateString("de-DE", {
  day: "2-digit",
  month: "long",
  year: "numeric",
});

/** Statement statuses (`Statement.status`) the start page asks for. */
const UNSUBMITTED = 0;
const SUBMITTED = 1;

/** How many rows a section lists before "Alle …" takes over. */
const MAX_ROWS = 5;

function MailIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="m3 7 9 6 9-6" />
    </svg>
  );
}

/**
 * One work section: an eyebrow, its primary action on the right (absent when
 * the user may not do it, never disabled), the content, and a "see all" link.
 */
function Section({
  label,
  action,
  to,
  seeAll,
  children,
}: {
  label: string;
  action?: ReactNode;
  to?: string;
  seeAll?: string;
  children: ReactNode;
}) {
  return (
    <section className="dash-section" aria-label={label}>
      <div className="dash-head">
        <h3 className="eyebrow">{label}</h3>
        {action}
      </div>
      {children}
      {to && seeAll && (
        <Link to={to} className="dash-seeall">
          {seeAll}
        </Link>
      )}
    </section>
  );
}

/** A section's primary action: a button-styled link to the form it opens. */
function PrimaryAction({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className="btn dash-action">
      {children}
    </Link>
  );
}

/** A compact panel of rows, with loading / error / empty fallbacks of its own. */
function ListPanel({
  loading,
  error = false,
  empty,
  children,
}: {
  loading: boolean;
  error?: boolean;
  empty: string;
  children: ReactNode[];
}) {
  if (loading) return <div className="dash-list dash-state muted">Lädt…</div>;
  if (error) return <div className="dash-list dash-state muted">Konnte nicht geladen werden.</div>;
  if (children.length === 0) return <div className="dash-list dash-state muted">{empty}</div>;
  return <div className="dash-list">{children}</div>;
}

/**
 * A readable stand-in for a link that carries no title. The panel deliberately
 * never shows the URL, so an untitled link is labelled by its bare host rather
 * than by the address it points at.
 */
function hostLabel(url: string): string {
  const bare = url.replace(/^[a-z]+:\/\//i, "").replace(/^www\./i, "");
  return bare.split("/")[0] || "Link";
}

/** One link in the collapsed row: its icon plate and title; the description is its tooltip. */
function LinkChip({ link }: { link: LinkBrief }) {
  const label = link.title || hostLabel(link.url);
  return (
    <a
      href={link.url}
      target="_blank"
      rel="noreferrer"
      className="dash-chip"
      title={link.description || undefined}
    >
      <span className="dash-link-mark" aria-hidden="true">
        {link.icon ? <img src={mediaUrl(link.icon)} alt="" /> : label.charAt(0).toUpperCase()}
      </span>
      <span className="dash-chip-title">{label}</span>
    </a>
  );
}

/**
 * One external link: its icon, its title and its short description — the three
 * things the old admin start page showed and the first SPA version dropped.
 * Links without an uploaded icon get their initial set in mono instead, like
 * the index label of a map sheet, so the grid never breaks up.
 */
function LinkTile({ link }: { link: LinkBrief }) {
  const label = link.title || hostLabel(link.url);
  return (
    <a href={link.url} target="_blank" rel="noreferrer" className="dash-link">
      <span className="dash-link-mark" aria-hidden="true">
        {link.icon ? <img src={mediaUrl(link.icon)} alt="" /> : label.charAt(0).toUpperCase()}
      </span>
      <span className="dash-link-text">
        <span className="dash-link-title">{label}</span>
        {link.description && <span className="dash-link-desc">{link.description}</span>}
      </span>
      <span className="dash-link-out" aria-hidden="true">
        ↗
      </span>
    </a>
  );
}

/** A row linking to its detail page, with optional small actions at its end. */
function Row({
  to,
  main,
  sub,
  meta,
  actions,
  muted = false,
}: {
  to: string;
  main: ReactNode;
  sub?: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  muted?: boolean;
}) {
  return (
    <div className={`dash-row${muted ? " is-muted" : ""}`}>
      <Link to={to} className="dash-row-link">
        <span className="dash-row-text">
          <span className="dash-row-main">{main}</span>
          {sub && <span className="dash-row-sub">{sub}</span>}
        </span>
        {meta && <span className="dash-row-meta">{meta}</span>}
      </Link>
      {actions && <span className="dash-row-actions">{actions}</span>}
    </div>
  );
}

/** A row action: a small ghost button with an icon and a label, never icon-only. */
function RowAction({ to, label, icon }: { to: string; label: string; icon?: ReactNode }) {
  return (
    <Link to={to} className="btn ghost dash-row-action">
      {icon}
      <span>{label}</span>
    </Link>
  );
}

/**
 * The external links, collapsed to one row of icons with their titles. The
 * full tiles, with descriptions, open on demand.
 */
function LinksRow({ links }: { links: LinkBrief[] }) {
  const [open, setOpen] = useState(false);
  return (
    <section className="dash-section dash-links-section" aria-label="Links">
      <div className="dash-head">
        <h3 className="eyebrow">Links</h3>
        <button
          type="button"
          className="dash-seeall dash-links-toggle"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? "Weniger" : "Alle Links"}
        </button>
      </div>
      {open ? (
        <div className="dash-links">
          <div className="dash-links-grid">
            {links.map((l) => (
              <LinkTile key={l.id} link={l} />
            ))}
          </div>
        </div>
      ) : (
        <div className="dash-links-row">
          {links.map((l) => (
            <LinkChip key={l.id} link={l} />
          ))}
        </div>
      )}
    </section>
  );
}

function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`;
}

/** The material section's body: a search, then counts from "Mein Material". */
function MaterialPanel({ lending }: { lending: boolean }) {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const mine = useApiQuery(["material", "mine"], () => unwrap(client.GET("/api/material/mine")));
  const data = mine.data;
  const held = data
    ? data.held.length + data.held_sizes.reduce((sum, s) => sum + s.quantity, 0)
    : 0;
  const counts = data
    ? [
        held > 0 && plural(held, "ausgeliehen", "ausgeliehen"),
        data.reservations.length > 0 &&
          plural(data.reservations.length, "Reservierung", "Reservierungen"),
        data.to_decide > 0 && plural(data.to_decide, "Anfrage zu entscheiden", "Anfragen zu entscheiden"),
      ].filter((c): c is string => Boolean(c))
    : [];
  return (
    <div className="dash-material">
      <form
        role="search"
        className="dash-search"
        onSubmit={(e) => {
          e.preventDefault();
          const text = q.trim();
          navigate(text ? `/kompass/material?q=${encodeURIComponent(text)}` : "/kompass/material");
        }}
      >
        <input
          type="search"
          aria-label="Material suchen"
          placeholder="Material suchen…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <button type="submit" className="btn ghost" aria-label="Suchen">
          →
        </button>
      </form>
      {mine.isLoading ? (
        <p className="dash-material-counts muted">Lädt…</p>
      ) : mine.isError ? (
        <p className="dash-material-counts muted">Konnte nicht geladen werden.</p>
      ) : counts.length === 0 ? (
        <p className="dash-material-counts muted">Du hast kein Material ausgeliehen.</p>
      ) : (
        <p className="dash-material-counts">
          {counts.map((c, i) => (
            <Fragment key={c}>
              {i > 0 && " · "}
              <Link to="/kompass/material/mine">{c}</Link>
            </Fragment>
          ))}
        </p>
      )}
      <div className="dash-material-links">
        <Link to="/kompass/material/mine" className="dash-seeall">
          Mein Material →
        </Link>
        {lending && (
          <Link to="/kompass/material/desk" className="dash-seeall">
            Ausgabe →
          </Link>
        )}
      </div>
    </div>
  );
}

export function Dashboard() {
  useDocumentTitle("Übersicht");
  const me = useMe();
  const { capable, can } = usePermissions();
  const site = useSite();
  const memberId = me.data?.member_id ?? null;
  const firstName = me.data?.name?.split(" ")[0];
  const hasMember = me.data?.capabilities.has_member ?? false;
  const mayMessage = capable("create_message");
  // Opening the Klettertreff list needs the one, creating the entry the other.
  const mayKlettertreff = capable("view_klettertreff") && capable("create_klettertreff");

  const groups = useGroups();
  // Both filters only narrow what the user may list anyway.
  const excursions = useApiQuery(["excursions", "mine", "upcoming"], () =>
    unwrap(
      client.GET("/api/members/excursions", { params: { query: { mine: true, upcoming: true } } }),
    ),
  );
  const statementsIn = (status: number) =>
    unwrap(client.GET("/api/finance/statements", { params: { query: { mine: true, status } } }));
  const openStatements = useApiQuery(["finance", "statements", "mine", UNSUBMITTED], () =>
    statementsIn(UNSUBMITTED),
  );
  const submittedStatements = useApiQuery(["finance", "statements", "mine", SUBMITTED], () =>
    statementsIn(SUBMITTED),
  );
  const links = useApiQuery(["links"], () => unwrap(client.GET("/api/startpage/links")));

  const myGroups: GroupOut[] = (groups.data ?? []).filter(
    (g) => memberId !== null && g.leiters.some((l) => l.id === memberId),
  );
  const myExcursions: ExcursionBrief[] = (excursions.data ?? []).slice(0, MAX_ROWS);
  const open: StatementBrief[] = (openStatements.data ?? []).slice(0, MAX_ROWS);
  const submitted: StatementBrief[] = (submittedStatements.data ?? []).slice(
    0,
    MAX_ROWS - open.length,
  );
  const statementsLoading = openStatements.isLoading || submittedStatements.isLoading;
  const statementsError = openStatements.isError || submittedStatements.isError;
  const visibleLinks = links.data ?? [];

  // A section is there when it offers its action or has items (or failed to
  // load them, which it says); one with neither is left out.
  const activity = (capable("create_excursion") ||
    myExcursions.length > 0 ||
    excursions.isError) && (
    <Section
      key="activity"
      label="Meine Aktivität"
      action={
        capable("create_excursion") && (
          <PrimaryAction to="/kompass/excursions?new=1">+ Neue Ausfahrt</PrimaryAction>
        )
      }
      to="/kompass/excursions"
      seeAll="Alle Ausfahrten →"
    >
      <ListPanel
        loading={excursions.isLoading}
        error={excursions.isError}
        empty="Keine anstehenden Ausfahrten."
      >
        {myExcursions.map((e) => (
          <Row
            key={e.id}
            to={`/kompass/excursions/${e.id}`}
            main={e.name || e.code || "Ausfahrt"}
            sub={[formatDate(e.date), e.place].filter(Boolean).join(" · ")}
            meta={`${e.participant_count ?? 0} TN`}
            actions={
              mayMessage && (
                <RowAction
                  to={`/kompass/mailer/messages/new?excursion=${e.id}`}
                  label="Nachricht"
                  icon={<MailIcon />}
                />
              )
            }
          />
        ))}
      </ListPanel>
    </Section>
  );

  // Shown to those who lead a group; when the groups fail to load, whether one
  // does is unknown, so a member sees the error rather than no section at all.
  const groupsFailed = groups.isError && memberId !== null;
  const groupsSection = (myGroups.length > 0 || groupsFailed) && (
    <Section key="groups" label="Meine Gruppen" to="/kompass/groups" seeAll="Alle Gruppen →">
      <ListPanel loading={false} error={groupsFailed} empty="">
        {myGroups.slice(0, MAX_ROWS).map((g) => (
          <Row
            key={g.id}
            to={`/kompass/groups/${g.id}/members`}
            main={g.name}
            sub={g.time_info || undefined}
            actions={
              (mayKlettertreff || mayMessage) && (
                <>
                  {mayKlettertreff && (
                    <RowAction to={`/kompass/klettertreff?new=1&group=${g.id}`} label="Klettertreff" />
                  )}
                  {mayMessage && (
                    <RowAction
                      to={`/kompass/mailer/messages/new?group=${g.id}`}
                      label="Nachricht"
                      icon={<MailIcon />}
                    />
                  )}
                </>
              )
            }
          />
        ))}
      </ListPanel>
    </Section>
  );

  const statementRow = (s: StatementBrief, muted: boolean) => (
    <Row
      key={s.id}
      to={`/kompass/finance/statements/${s.id}`}
      main={s.title || "Abrechnung"}
      sub={s.status_display ? <Badge>{s.status_display}</Badge> : undefined}
      meta={s.total_pretty || undefined}
      muted={muted}
    />
  );
  const statements = (capable("create_statement") ||
    open.length + submitted.length > 0 ||
    statementsError) && (
    <Section
      key="statements"
      label="Abrechnungen"
      action={
        capable("create_statement") && (
          <PrimaryAction to="/kompass/finance/statements/new">+ Neue Abrechnung</PrimaryAction>
        )
      }
      to="/kompass/finance/statements"
      seeAll="Alle Abrechnungen →"
    >
      <ListPanel loading={statementsLoading} error={statementsError} empty="Keine offenen Abrechnungen.">
        {[...open.map((s) => statementRow(s, false)), ...submitted.map((s) => statementRow(s, true))]}
      </ListPanel>
    </Section>
  );

  const material = hasMember && (
    <Section key="material" label="Material">
      <MaterialPanel lending={can("equipment.manage_lending")} />
    </Section>
  );

  // Activities on the left, money and material on the right. When one side is
  // empty, the other's sections share both columns instead.
  const left = [activity, groupsSection].filter(Boolean);
  const right = [statements, material].filter(Boolean);
  const stacks = left.length > 0 && right.length > 0 ? [left, right] : [...left, ...right].map((s) => [s]);

  return (
    <div className="dashboard">
      <header className="dash-hero">
        <ContourField rings={9} cx={104} cy={30} />
        <KompassMark size={44} />
        <div className="dash-hero-text">
          <h2 className="dash-hero-title">
            {firstName && memberId !== null ? (
              <>
                Willkommen,{" "}
                <Link to={`/kompass/members/${memberId}`} className="dash-hero-name">
                  {firstName}
                </Link>
              </>
            ) : firstName ? (
              `Willkommen, ${firstName}`
            ) : (
              "Willkommen zurück"
            )}
          </h2>
          <p className="dash-hero-sub">Kompass · Verwaltung der {site.display_name}</p>
        </div>
        <div className="dash-hero-side">
          {/* For messages about no single excursion or group. */}
          {mayMessage && (
            <Link to="/kompass/mailer/messages/new" className="btn dash-hero-cta">
              <MailIcon />
              Nachricht senden
            </Link>
          )}
          {/* The admin index linked the user manual the backend serves (getstarted). */}
          <a
            href={mediaUrl(DOCUMENTATION_PATH)}
            target="_blank"
            rel="noreferrer"
            className="dash-hero-docs"
          >
            Dokumentation ↗
          </a>
          <span className="dash-hero-meta">Stand · {today}</span>
        </div>
      </header>

      {stacks.length > 0 && (
        <div className="dash-columns">
          {stacks.map((stack, i) => (
            <div key={i} className="dash-stack">
              {stack}
            </div>
          ))}
        </div>
      )}

      {visibleLinks.length > 0 && <LinksRow links={visibleLinks} />}
    </div>
  );
}
