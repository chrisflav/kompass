import { act, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { holds, useGrant, useHiddenFields, usePermissions, useMe } from "./me";
import type { HeldGrants, HeldScope } from "./me";
import { renderHookWithApp } from "../test/utils";
import { api, DEFAULT_ME, http, HttpResponse, server, useMe as mockMe } from "../test/server";

const AT = (scope: HeldScope["scope"], groups: number[] = []): HeldScope => ({ scope, groups });

describe("holds", () => {
  const me = {
    member_id: 7,
    leads: { groups: [3], excursions: [11] },
    grants: {
      "ledgers.manage": [AT("all")],
      "members.view": [AT("led_groups"), AT("groups", [5])],
      "members.edit": [AT("self")],
      "statements.edit": [AT("own"), AT("led_excursions")],
    },
  };

  it("asks for any scope without a target", () => {
    expect(holds(me, "members.view")).toBe(true);
    expect(holds(me, "members.delete")).toBe(false);
  });

  it("asks for scope `all` with \"all\", as a global codename did", () => {
    expect(holds(me, "ledgers.manage", "all")).toBe(true);
    expect(holds(me, "members.view", "all")).toBe(false);
  });

  it("reaches an object's groups through `groups` and `led_groups`", () => {
    expect(holds(me, "members.view", { groups: [5] })).toBe(true);
    expect(holds(me, "members.view", { groups: [3, 9] })).toBe(true);
    expect(holds(me, "members.view", { groups: [9] })).toBe(false);
    expect(holds(me, "members.view", {})).toBe(false);
  });

  it("reaches the member itself, what it created and the excursions it leads", () => {
    expect(holds(me, "members.edit", { member: 7 })).toBe(true);
    expect(holds(me, "members.edit", { member: 8 })).toBe(false);
    expect(holds(me, "statements.edit", { creator: 7 })).toBe(true);
    expect(holds(me, "statements.edit", { creator: 8, excursion: 11 })).toBe(true);
    expect(holds(me, "statements.edit", { creator: 8, excursion: 12 })).toBe(false);
    expect(holds(me, "statements.edit", { excursion: null })).toBe(false);
  });

  it("reaches every object with `all`", () => {
    expect(holds(me, "ledgers.manage", { groups: [] })).toBe(true);
  });

  it("reaches nothing of one's own without a member", () => {
    const admin = { ...me, member_id: null };
    expect(holds(admin, "members.edit", { member: null })).toBe(false);
    expect(holds(admin, "statements.edit", { creator: null })).toBe(false);
  });

  it("holds nothing before /me has answered", () => {
    expect(holds(undefined, "members.view")).toBe(false);
  });
});

describe("usePermissions", () => {
  it("reads the grants of /me", async () => {
    mockMe({ grants: { "ledgers.manage": [AT("all")], "members.view": [AT("led_groups")] } });
    const { captured } = renderHookWithApp(() => usePermissions());
    await waitFor(() => expect(captured.current?.loaded).toBe(true));
    expect(captured.current?.has("ledgers.manage")).toBe(true);
    expect(captured.current?.has("members.view", "all")).toBe(false);
    expect(captured.current?.has("website.manage")).toBe(false);
    expect(captured.current?.hasAny("website.manage", "members.view")).toBe(true);
    expect(captured.current?.hasAny("website.manage", "events.manage")).toBe(false);
  });

  it("reads no codenames: permissions alone grant nothing", async () => {
    mockMe({ grants: {}, permissions: ["finance.add_ledger"] });
    const { captured } = renderHookWithApp(() => usePermissions());
    await waitFor(() => expect(captured.current?.loaded).toBe(true));
    expect(captured.current?.has("ledgers.manage")).toBe(false);
  });

  it("denies everything until /me has answered, so nothing flashes", () => {
    const { captured } = renderHookWithApp(() => usePermissions());
    expect(captured.current?.loaded).toBe(false);
    expect(captured.current?.has("members.view")).toBe(false);
    expect(captured.current?.hasAny("members.view", "accounts.view")).toBe(false);
  });

  it("treats a backend without grants as holding none", async () => {
    mockMe({ grants: undefined as unknown as HeldGrants });
    const { captured } = renderHookWithApp(() => usePermissions());
    await waitFor(() => expect(captured.current?.loaded).toBe(true));
    expect(captured.current?.has("members.view")).toBe(false);
    expect(captured.current?.isSuperuser).toBe(false);
  });
});

describe("useGrant", () => {
  it("answers one capability, with a target", async () => {
    mockMe({ member_id: 7, grants: { "members.edit": [AT("self")] } });
    const { captured } = renderHookWithApp(() => ({
      any: useGrant("members.edit"),
      own: useGrant("members.edit", { member: 7 }),
      other: useGrant("members.edit", { member: 8 }),
    }));
    await waitFor(() => expect(captured.current?.any).toBe(true));
    expect(captured.current?.own).toBe(true);
    expect(captured.current?.other).toBe(false);
  });
});

describe("useMe fallbacks", () => {
  it("treats a backend that omits the new fields as having no extra rights", async () => {
    // Older deployments answered /me without `is_superuser` or `permissions`.
    server.use(
      http.get(api("/api/members/me"), () =>
        HttpResponse.json({
          user_id: 1,
          username: "alt",
          name: "Alt Bestand",
          member_id: null,
          is_staff: true,
        }),
      ),
    );
    const { captured } = renderHookWithApp(() => useMe());
    await waitFor(() => expect(captured.current?.data).toBeDefined());
    expect(captured.current?.data).toMatchObject({
      is_superuser: false,
      permissions: [],
      grants: {},
      leads: { groups: [], excursions: [] },
      hidden_fields: {},
    });
  });

  it("does not fetch at all without a token", () => {
    localStorage.removeItem("kompass_token");
    const { captured } = renderHookWithApp(() => useMe(), undefined, { authenticated: false });
    expect(captured.current?.fetchStatus).toBe("idle");
    expect(captured.current?.data).toBeUndefined();
  });

  it("drops the Authorization header once the token is gone", async () => {
    // A refetch can outlive the token (logout mid-flight); the request must then
    // go out unauthenticated rather than sending "Bearer null".
    let seen: string | null = "unset";
    server.use(
      http.get(api("/api/members/me"), ({ request }) => {
        seen = request.headers.get("Authorization");
        return HttpResponse.json({
          user_id: 1,
          username: "x",
          name: "X",
          member_id: null,
          is_staff: true,
          is_superuser: false,
          permissions: [],
        });
      }),
    );
    const { captured } = renderHookWithApp(() => useMe());
    await waitFor(() => expect(captured.current?.data).toBeDefined());
    expect(seen).toBe("Bearer test-token");

    localStorage.removeItem("kompass_token");
    await act(async () => void (await captured.current!.refetch()));
    expect(seen).toBeNull();
  });

  it("surfaces a failing /me as an error rather than hanging", async () => {
    server.use(
      http.get(api("/api/members/me"), () => new HttpResponse(null, { status: 500 })),
    );
    const { captured } = renderHookWithApp(() => useMe());
    await waitFor(() => expect(captured.current?.error).toBeTruthy());
    expect(captured.current?.error?.message).toBe("Konnte aktuelle Anmeldung nicht laden.");
  });
});

describe("useHiddenFields", () => {
  it("shows every field until /me has answered", () => {
    const { captured } = renderHookWithApp(() => useHiddenFields());
    expect(captured.current?.shown("member", "phone_number")).toBe(true);
    expect(captured.current?.omit({ phone_number: "1" }, "member")).toEqual({ phone_number: "1" });
  });

  it("shows every field of a model /me names no hidden fields for", async () => {
    mockMe({ hidden_fields: { member: ["iban"] } as typeof DEFAULT_ME.hidden_fields });
    const { captured } = renderHookWithApp(() => useHiddenFields());
    await waitFor(() => expect(captured.current?.shown("member", "iban")).toBe(false));
    expect(captured.current?.shown("group", "description")).toBe(true);
    expect(captured.current?.when("group", "description", 1, 2)).toEqual([1, 2]);
    expect(captured.current?.omit({ description: "" }, "group")).toEqual({ description: "" });
  });

  it("filters rows and items, and omits fields under their id names", async () => {
    mockMe({
      hidden_fields: {
        ...DEFAULT_ME.hidden_fields,
        group: ["leiters", "contact_email", "weekday"],
      },
    });
    const { captured } = renderHookWithApp(() => useHiddenFields());
    await waitFor(() => expect(captured.current?.shown("group", "weekday")).toBe(false));
    const hidden = captured.current!;
    expect(hidden.when("group", "weekday", "a")).toEqual([]);
    expect(
      hidden.rows([{ field: "name" }, { field: "weekday" }, { label: "derived" }], "group"),
    ).toEqual([{ field: "name" }, { label: "derived" }]);
    expect(
      hidden.omit(
        { name: "x", weekday: 1, leiter_ids: [1], contact_email_id: 2, start_time: null },
        "group",
      ),
    ).toEqual({ name: "x", start_time: null });
  });
});
