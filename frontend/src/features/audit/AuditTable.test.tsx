import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { renderWithApp } from "../../test/utils";
import { AuditTable, formatDateTime } from "./AuditTable";
import type { AuditAction, AuditEntry } from "./api";

const ACTIONS: AuditAction[] = [{ name: "update", label: "Geändert", kind: "write" }];

function entry(overrides: Partial<AuditEntry> = {}): AuditEntry {
  return {
    id: 1,
    timestamp: "2026-03-04T10:30:00Z",
    kind: "write",
    action: "update",
    model: "members.member",
    object_id: "42",
    object_repr: "Anna Ärmel",
    actor_id: 7,
    actor_label: "Hannah Beckers",
    client: "kompass",
    ip: "10.0.0.1",
    user_agent: "",
    request_id: "req-1",
    path: "/api/members/42",
    data: {},
    ...overrides,
  };
}

describe("formatDateTime", () => {
  it("renders a German date and time", () => {
    expect(formatDateTime("2026-03-04T10:30:00Z")).toMatch(/2026/);
  });

  it("returns an unparseable value unchanged", () => {
    expect(formatDateTime("not-a-date")).toBe("not-a-date");
  });
});

describe("AuditTable", () => {
  it("says so when there are no entries", () => {
    renderWithApp(<AuditTable entries={[]} actions={ACTIONS} />, { authenticated: false });
    expect(screen.getByText("Keine Einträge.")).toBeInTheDocument();
  });

  it("shows the known action's label, falling back to the raw name", () => {
    renderWithApp(
      <AuditTable
        entries={[entry({ action: "update" }), entry({ id: 2, action: "member.echo_requested" })]}
        actions={ACTIONS}
      />,
      { authenticated: false },
    );
    expect(screen.getByText("Geändert")).toBeInTheDocument();
    expect(screen.getByText("member.echo_requested")).toBeInTheDocument();
  });

  it("falls back to the raw action name while the actions list has not loaded", () => {
    renderWithApp(<AuditTable entries={[entry()]} />, { authenticated: false });
    expect(screen.getByText("update")).toBeInTheDocument();
  });

  it("shows anonym for an entry without an actor", () => {
    renderWithApp(<AuditTable entries={[entry({ actor_id: null, actor_label: "" })]} />, {
      authenticated: false,
    });
    expect(screen.getByText("anonym")).toBeInTheDocument();
  });

  it("shows the object's description, or its id when there is none", () => {
    renderWithApp(
      <AuditTable
        entries={[
          entry({ object_repr: "Anna Ärmel" }),
          entry({ id: 2, object_repr: "", object_id: "43" }),
          entry({ id: 3, object_repr: "", object_id: "" }),
        ]}
      />,
      { authenticated: false },
    );
    expect(screen.getByText(/members\.member · Anna Ärmel/)).toBeInTheDocument();
    expect(screen.getByText(/members\.member · 43/)).toBeInTheDocument();
    // Neither a description nor an id: just the model, nothing after it.
    expect(screen.getAllByText("members.member").length).toBeGreaterThan(0);
  });

  it("shows the IP column by default", () => {
    renderWithApp(<AuditTable entries={[entry()]} />, { authenticated: false });
    expect(screen.getByText("IP")).toBeInTheDocument();
    expect(screen.getByText("10.0.0.1")).toBeInTheDocument();
  });

  it("hides the IP column when asked to", () => {
    renderWithApp(<AuditTable entries={[entry()]} showIp={false} />, { authenticated: false });
    expect(screen.queryByText("IP")).not.toBeInTheDocument();
  });

  it("shows a dash for an entry without an IP (a non-auditor's history tab)", () => {
    renderWithApp(<AuditTable entries={[entry({ ip: null })]} />, { authenticated: false });
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
  });

  it("shows a dash for an entry without a request id", () => {
    renderWithApp(<AuditTable entries={[entry({ request_id: "" })]} />, { authenticated: false });
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
  });

  it("shows the request id as plain text without a click handler", () => {
    renderWithApp(<AuditTable entries={[entry({ request_id: "req-9" })]} />, {
      authenticated: false,
    });
    expect(screen.getByText("req-9")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "req-9" })).not.toBeInTheDocument();
  });

  it("clicking a request id reports it", async () => {
    const onRequestClick = vi.fn();
    const { user } = renderWithApp(
      <AuditTable entries={[entry({ request_id: "req-9" })]} onRequestClick={onRequestClick} />,
      { authenticated: false },
    );
    await user.click(screen.getByRole("button", { name: "req-9" }));
    expect(onRequestClick).toHaveBeenCalledWith("req-9");
  });

  it("renders the changes of an update as old → new per field", () => {
    renderWithApp(
      <AuditTable
        entries={[
          entry({
            data: { changes: { email: ["alt@example.org", "neu@example.org"], active: [false, true] } },
          }),
        ]}
      />,
      { authenticated: false },
    );
    expect(screen.getByText("email: alt@example.org → neu@example.org")).toBeInTheDocument();
    expect(screen.getByText("active: false → true")).toBeInTheDocument();
  });

  it("renders a change pair that is not an array as before=undefined", () => {
    renderWithApp(
      <AuditTable entries={[entry({ data: { changes: { note: "not-a-pair" } } })]} />,
      { authenticated: false },
    );
    expect(screen.getByText("note: – → not-a-pair")).toBeInTheDocument();
  });

  it("renders the fields of a create", () => {
    renderWithApp(
      <AuditTable entries={[entry({ data: { values: { subject: "Hallo", sent: false } } })]} />,
      { authenticated: false },
    );
    expect(screen.getByText("subject: Hallo")).toBeInTheDocument();
    expect(screen.getByText("sent: false")).toBeInTheDocument();
  });

  it("renders an m2m change's relations as a count", () => {
    renderWithApp(
      <AuditTable entries={[entry({ data: { relations: { to_groups: [5, 6, 7] } } })]} />,
      { authenticated: false },
    );
    expect(screen.getByText("to_groups: 3 Einträge")).toBeInTheDocument();
  });

  it("renders a list's ids as a count", () => {
    renderWithApp(<AuditTable entries={[entry({ data: { ids: [1, 2, 3, 4] } })]} />, {
      authenticated: false,
    });
    expect(screen.getByText("4 Einträge")).toBeInTheDocument();
  });

  it("falls back to the fields of an event's own payload", () => {
    renderWithApp(
      <AuditTable entries={[entry({ data: { member_id: 9, reason: "manuell" } })]} />,
      { authenticated: false },
    );
    expect(screen.getByText("member_id: 9")).toBeInTheDocument();
    expect(screen.getByText("reason: manuell")).toBeInTheDocument();
  });

  it("shows a dash for an entry with no data at all", () => {
    renderWithApp(<AuditTable entries={[entry({ data: {} })]} />, { authenticated: false });
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
  });

  it("stringifies a non-primitive changed value", () => {
    renderWithApp(
      <AuditTable
        entries={[entry({ data: { changes: { groups: [null, { id: 5, name: "Klettergruppe" }] } } })]}
      />,
      { authenticated: false },
    );
    expect(
      screen.getByText('groups: – → {"id":5,"name":"Klettergruppe"}'),
    ).toBeInTheDocument();
  });
});
