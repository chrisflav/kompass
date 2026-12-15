import { useEffect, useState } from "react";
import { keepPreviousData } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { client, unwrap } from "../../api/http";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { useMe } from "../../api/me";
import {
  Badge,
  Button,
  PageHeader,
  QueryBoundary,
  SearchableSelect,
} from "../../components/ui";
import { useCart, WithCart } from "./cart";
import {
  BASE,
  DeficitButton,
  mediaUrl,
  partStatusLabel,
  period,
  setTypes,
  useOwnerGroups,
  useTags,
  type PartMatch,
  type ProductTypeCard,
} from "./shared";

/** ``value``, once it has stopped changing for a moment: typing asks the server once, not per key. */
function useSettled<T>(value: T, ms = 250): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return settled;
}

function Availability({ card }: { card: ProductTypeCard }) {
  if (card.set_entries.length > 0) {
    // ``available_direct`` counts the whole sets free without another group's approval.
    const sets = card.sets ?? 0;
    const tone = sets === 0 ? "danger" : card.available_direct === 0 ? "warning" : "success";
    return (
      <span className="availability">
        <Badge tone={tone}>{sets === 1 ? "1 Satz frei" : `${sets} Sätze frei`}</Badge>
        {sets > card.available_direct ? (
          <span className="muted small">{sets - card.available_direct} mit Freigabe</span>
        ) : (
          <span className="muted small">
            {card.total === 1 ? "1 Satz" : `${card.total} Sätze`} aus {card.set_entries.length}{" "}
            {card.set_entries.length === 1 ? "Produkt" : "Produkten"}
          </span>
        )}
      </span>
    );
  }
  if (card.total === 0) return <span className="muted small">noch keine Teile</span>;
  if (card.sets !== null) {
    return (
      <span className="availability">
        <Badge tone={card.sets === 0 ? (card.available === 0 ? "danger" : "warning") : "success"}>
          {card.sets === 1 ? "1 Satz frei" : `${card.sets} Sätze frei`}
        </Badge>
        <span className="muted small">
          {card.available} / {card.total} Teile
        </span>
      </span>
    );
  }
  const tone = card.available === 0 ? "danger" : card.available_direct === 0 ? "warning" : "success";
  return (
    <span className="availability">
      <Badge tone={tone}>
        {card.available} / {card.total} frei
      </Badge>
      {card.available > card.available_direct && (
        <span className="muted small">
          {card.available - card.available_direct} mit Freigabe
        </span>
      )}
    </span>
  );
}

function TypeCard({ card }: { card: ProductTypeCard }) {
  const cart = useCart();
  return (
    <article className="material-card">
      <Link to={`${BASE}/types/${card.id}`} className="material-card-photo">
        {card.photo ? <img src={mediaUrl(card.photo)} alt="" loading="lazy" /> : <span aria-hidden>◇</span>}
      </Link>
      <div className="material-card-body">
        {/* What it is first (Karabiner), then which one: name, manufacturer, description. */}
        {card.product_group ? (
          <>
            <span className="material-card-group">{card.product_group}</span>
            <span className="material-card-name">
              <Link to={`${BASE}/types/${card.id}`}>{card.name}</Link>
              {[card.manufacturer, card.description.trim()]
                .filter(Boolean)
                .map((part, i) => (
                  <span key={i} className="muted">
                    {" · "}
                    {part}
                  </span>
                ))}
            </span>
          </>
        ) : (
          <>
            <Link to={`${BASE}/types/${card.id}`} className="material-card-title">
              {card.name}
            </Link>
            <span className="muted small material-card-name">
              {[card.manufacturer, card.description.trim()].filter(Boolean).join(" · ") || " "}
            </span>
          </>
        )}
        <div className="material-card-tags">
          {card.is_psa && <Badge tone="info">PSA</Badge>}
          {/* Every piece retired: only the material team gets it, to add new ones. */}
          {card.retired && <Badge tone="danger">ausgesondert</Badge>}
          {card.tags.map((t) => (
            <Badge key={t.id}>{t.name}</Badge>
          ))}
        </div>
        <div className="material-card-foot">
          <Availability card={card} />
          {card.sets !== null ? (
            <Button
              variant="ghost"
              disabled={card.sets === 0}
              onClick={() =>
                card.set_entries.length > 0
                  ? cart.addSet(card.name, setTypes(card))
                  : cart.addSizes(
                      card.name,
                      card.sizes.map((s) => ({ id: s.id, name: s.name, quantity: s.per_set })),
                    )
              }
              aria-label={`Satz ${card.name} in den Korb`}
            >
              + Satz
            </Button>
          ) : (
            <Button
              variant="ghost"
              disabled={card.available === 0}
              onClick={() => cart.addType({ id: card.id, name: card.name })}
              aria-label={`${card.name} in den Korb`}
            >
              + Korb
            </Button>
          )}
        </div>
      </div>
    </article>
  );
}

/**
 * The piece with exactly the PSA ID searched for, above the types the search
 * finds. A piece built into another comes as that assembly, which is what is
 * lent, naming the ID that matched.
 */
function PartHit({ part }: { part: PartMatch }) {
  const cart = useCart();
  const me = useMe();
  const inCart = cart.lines.some((l) => l.key === `p${part.id}`);
  // As on the piece's page: what one holds already is not borrowed again.
  const mine = part.holder !== null && part.holder.id === (me.data?.member_id ?? null);
  const name = part.psa_id ?? part.label;
  return (
    <div className="material-hit" role="region" aria-label="Direkter Treffer">
      <span className="muted small">Direkter Treffer</span>
      <Link to={`${BASE}/parts/${part.id}`}>
        Teil <span className="mono">{name}</span> – {part.product_type.name}
        {part.status !== "active" && ` (${partStatusLabel(part.status)})`}
      </Link>
      {part.matched && (
        <span className="muted small">
          enthält <span className="mono">{part.matched}</span>
        </span>
      )}
      {/* Only an active piece can be lent; the status above says why not. */}
      {part.status === "active" && !mine && (
        <Button
          variant="primary"
          disabled={inCart}
          onClick={() => cart.addPart(part)}
          // The name read out holds the text shown, and says when it is in the cart.
          aria-label={inCart ? `Teil ${name} im Korb` : `Teil ${name} in den Korb`}
        >
          {inCart ? "im Korb" : "In den Korb"}
        </Button>
      )}
      {mine && <span className="muted small">bei dir</span>}
    </div>
  );
}

/** The material browser: what there is, and how much of it is free in the chosen period. */
export function Catalogue() {
  const cart = useCart();
  const navigate = useNavigate();
  // The start page's material search arrives with `?q=`.
  const [searchParams] = useSearchParams();
  const [q, setQ] = useState(() => searchParams.get("q") ?? "");
  const [tag, setTag] = useState("");
  const [group, setGroup] = useState("");
  const tags = useTags();
  const groups = useOwnerGroups();
  // A group that stops owning material leaves the list; drop it from the filter
  // too, or the catalogue stays filtered by it with no way to clear it.
  useEffect(() => {
    if (group && groups.data && !groups.data.some((g) => String(g.id) === group)) setGroup("");
  }, [group, groups.data]);
  const search = useSettled(q);
  const query = useApiQuery(
    ["material", "types", search, tag, group, cart.start, cart.end],
    () =>
      unwrap(
        client.GET("/api/material/types", {
          params: {
            query: {
              q: search,
              tag: tag ? Number(tag) : undefined,
              group: group ? Number(group) : undefined,
              start: cart.start,
              end: cart.end,
              // What one can borrow oneself: pieces one keeps already are not free.
              mine: true,
            },
          },
        }),
      ),
    // Keep the cards of the last search on screen while the next one loads.
    { placeholderData: keepPreviousData },
  );

  // A search for a piece's PSA ID offers that piece, above the types it finds.
  const hits = useApiQuery(
    ["material", "parts", "match", search.trim()],
    () =>
      unwrap(client.GET("/api/material/parts/match", { params: { query: { code: search.trim() } } })),
    { enabled: search.trim().length > 0 },
  );

  // Only the direct hit is offered: the piece with the whole ID searched for.
  // PSA IDs are unique ignoring case, so the server finds one piece at most;
  // were there more, it puts the one written as typed first.
  const direct = hits.data?.[0];

  // Enter on an ID printed on a piece opens that piece; anything else just filters.
  const lookup = useApiMutation(
    (code: string) =>
      unwrap(client.GET("/api/material/parts/lookup", { params: { query: { code } } })),
    { onSuccess: (part) => navigate(`${BASE}/parts/${part.id}`), onError: () => undefined },
  );

  return (
    <div>
      <PageHeader breadcrumbs={[{ label: "Material" }]} subtitle={`Frei ${period(cart.start, cart.end)}`} />
      <WithCart always>
          <div className="list-toolbar">
            <input
              type="search"
              className="list-search"
              aria-label="Material suchen"
              placeholder="Suchen oder ID eingeben…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && q.trim()) lookup.mutate(q.trim());
              }}
            />
            <SearchableSelect
              label="Tag"
              value={tag}
              onChange={setTag}
              options={(tags.data ?? []).map((t) => ({ value: String(t.id), label: t.name }))}
            />
            {/* Only groups owning material are offered; with none, there is nothing to filter by. */}
            {Boolean(groups.data?.length) && (
              <SearchableSelect
                label="Gruppe"
                value={group}
                onChange={setGroup}
                options={(groups.data ?? []).map((g) => ({ value: String(g.id), label: g.name }))}
              />
            )}
          </div>
          {direct && <PartHit part={direct} />}
          <QueryBoundary query={query} empty="Kein Material gefunden.">
            {(cards) => (
              <div className={`material-grid${query.isPlaceholderData ? " is-stale" : ""}`}>
                {cards.map((card) => (
                  <TypeCard key={card.id} card={card} />
                ))}
              </div>
            )}
          </QueryBoundary>
          <p className="muted small">
            Nicht dabei, was du brauchst? <DeficitButton start={cart.start} end={cart.end} link />
          </p>
      </WithCart>
    </div>
  );
}
