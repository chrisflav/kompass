import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { api, DEFAULT_ME, http, HttpResponse, server, useMe } from "../../test/server";
import { renderRoute } from "../../test/utils";

const ACTIONS = [
  { name: "update", label: "Geändert", kind: "write" },
  { name: "member.echo_requested", label: "Echo angefragt", kind: "event" },
];

function withAudit(overrides: Record<string, unknown> = {}) {
  useMe({
    capabilities: { ...DEFAULT_ME.capabilities, view_audit: true },
    ...overrides,
  });
}

function entry(id: number, overrides: Record<string, unknown> = {}) {
  return {
    id,
    timestamp: "2026-03-04T10:30:00Z",
    kind: "write",
    action: "update",
    model: "members.member",
    object_id: "42",
    actor_id: 7,
    actor_label: "Hannah Beckers",
    client: "kompass",
    ip: "10.0.0.1",
    user_agent: "",
    request_id: `req-${id}`,
    path: "/api/members/42",
    data: { changes: { email: ["alt@example.org", "neu@example.org"] } },
    ...overrides,
  };
}

describe("Protokoll — access", () => {
  it("shows a short message without the view_audit capability", async () => {
    useMe({});
    renderRoute("/kompass/protokoll");
    expect(
      await screen.findByText("Du darfst das Protokoll nicht einsehen."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Filtern")).not.toBeInTheDocument();
  });
});

describe("Protokoll — list and paging", () => {
  it("lists the newest entries first and loads older ones on request", async () => {
    withAudit();
    const requests: URLSearchParams[] = [];
    server.use(
      http.get(api("/api/audit/actions"), () => HttpResponse.json(ACTIONS)),
      http.get(api("/api/audit/entries"), ({ request }) => {
        const params = new URL(request.url).searchParams;
        requests.push(params);
        return HttpResponse.json(
          !params.get("before_id")
            ? { items: [entry(1)], more: true, next_before_id: 1 }
            : { items: [entry(2, { object_id: "4711" })], more: false, next_before_id: null },
        );
      }),
    );
    const { user } = renderRoute("/kompass/protokoll");

    expect(await screen.findByText("Geändert")).toBeInTheDocument();
    expect(screen.getByText(/members\.member · 42/)).toBeInTheDocument();
    expect(requests[0].get("before_id")).toBeNull();
    expect(requests[0].get("limit")).toBe("50");

    const loadMore = screen.getByRole("button", { name: "Ältere laden" });
    await user.click(loadMore);
    expect(await screen.findByText(/members\.member · 4711/)).toBeInTheDocument();
    // The second request picks up at the server's cursor (keyset paging).
    expect(requests[1].get("before_id")).toBe("1");
    // Nothing more after the second page: the button goes away.
    expect(screen.queryByRole("button", { name: "Ältere laden" })).not.toBeInTheDocument();
  });

  it("says so when nothing matches", async () => {
    withAudit();
    server.use(
      http.get(api("/api/audit/actions"), () => HttpResponse.json(ACTIONS)),
      http.get(api("/api/audit/entries"), () => HttpResponse.json({ items: [], more: false })),
    );
    renderRoute("/kompass/protokoll");
    expect(await screen.findByText("Keine Einträge.")).toBeInTheDocument();
  });
});

describe("Protokoll — filters", () => {
  function filterable() {
    withAudit();
    const requests: URLSearchParams[] = [];
    server.use(
      http.get(api("/api/audit/actions"), () => HttpResponse.json(ACTIONS)),
      http.get(api("/api/audit/entries"), ({ request }) => {
        requests.push(new URL(request.url).searchParams);
        return HttpResponse.json({ items: [entry(1)], more: false });
      }),
    );
    return requests;
  }

  it("applies the Art select immediately", async () => {
    const requests = filterable();
    const { user } = renderRoute("/kompass/protokoll");
    await screen.findByText("Geändert");

    await user.click(screen.getByRole("button", { name: /Art:/ }));
    await user.click(
      within(document.querySelector(".ms-dropdown") as HTMLElement).getByText("Lesen"),
    );
    await waitFor(() => expect(requests[requests.length - 1].get("kind")).toBe("read"));
  });

  it("applies the Aktion select immediately, built from the known actions", async () => {
    const requests = filterable();
    const { user } = renderRoute("/kompass/protokoll");
    await screen.findByText("Geändert");

    await user.click(screen.getByRole("button", { name: /Aktion:/ }));
    await user.click(
      within(document.querySelector(".ms-dropdown") as HTMLElement).getByText("Echo angefragt"),
    );
    await waitFor(() =>
      expect(requests[requests.length - 1].get("action")).toBe("member.echo_requested"),
    );
  });

  it("applies Von/Bis immediately and the text filters only once Filtern is pressed", async () => {
    const requests = filterable();
    const { user } = renderRoute("/kompass/protokoll");
    await screen.findByText("Geändert");

    await user.type(screen.getByLabelText("Objekt-Typ"), "members.member");
    await user.type(screen.getByLabelText("Objekt-ID"), "42");
    await user.type(screen.getByLabelText("Benutzer-ID"), "7");
    // Typing alone must not have gone out as a request yet.
    expect(requests[requests.length - 1].get("model")).toBeNull();

    await user.type(screen.getByLabelText("Von"), "2026-01-01");
    await waitFor(() => expect(requests[requests.length - 1].get("since")).toBe("2026-01-01"));
    // Von's own request already carries the text fields typed before it.
    expect(requests[requests.length - 1].get("model")).toBeNull();

    await user.type(screen.getByLabelText("Bis"), "2026-01-31");
    await waitFor(() => expect(requests[requests.length - 1].get("until")).toBe("2026-01-31"));

    await user.click(screen.getByRole("button", { name: "Filtern" }));
    await waitFor(() => {
      const last = requests[requests.length - 1];
      expect(last.get("model")).toBe("members.member");
      expect(last.get("object_id")).toBe("42");
      expect(last.get("actor")).toBe("7");
    });
  });

  it("ignores a non-numeric Benutzer-ID rather than sending it", async () => {
    const requests = filterable();
    const { user } = renderRoute("/kompass/protokoll");
    await screen.findByText("Geändert");

    await user.type(screen.getByLabelText("Benutzer-ID"), "abc");
    await user.click(screen.getByRole("button", { name: "Filtern" }));
    await waitFor(() => expect(requests.length).toBeGreaterThan(1));
    expect(requests[requests.length - 1].get("actor")).toBeNull();
  });

  it("applies a typed Anfrage-ID only once Filtern is pressed", async () => {
    const requests = filterable();
    const { user } = renderRoute("/kompass/protokoll");
    await screen.findByText("Geändert");

    await user.type(screen.getByLabelText("Anfrage-ID"), "req-77");
    expect(requests[requests.length - 1].get("request_id")).toBeNull();

    await user.click(screen.getByRole("button", { name: "Filtern" }));
    await waitFor(() =>
      expect(requests[requests.length - 1].get("request_id")).toBe("req-77"),
    );
  });

  it("filters by a clicked request id, and resets every filter", async () => {
    const requests = filterable();
    const { user } = renderRoute("/kompass/protokoll");
    await screen.findByText("Geändert");

    await user.click(screen.getByRole("button", { name: "req-1" }));
    await waitFor(() => expect(requests[requests.length - 1].get("request_id")).toBe("req-1"));
    expect(screen.getByLabelText("Anfrage-ID")).toHaveValue("req-1");

    const reset = screen.getByRole("button", { name: "Filter zurücksetzen" });
    await user.click(reset);
    await waitFor(() => expect(requests[requests.length - 1].get("request_id")).toBeNull());
    expect(screen.getByLabelText("Anfrage-ID")).toHaveValue("");
    expect(screen.queryByRole("button", { name: "Filter zurücksetzen" })).not.toBeInTheDocument();
  });
});
