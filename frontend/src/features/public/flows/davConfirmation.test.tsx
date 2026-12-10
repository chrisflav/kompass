import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { api, http, HttpResponse, server } from "../../../test/server";
import { renderWithApp } from "../../../test/utils";
import { DavConfirmationFlow } from "./DavConfirmation";

const KEY = "SIGNIERT";
const URL = `/api/members/public/dav-confirmation/${KEY}`;
const MEMBER = { name: "Dora Dav", dav_badge_no: "114/00/123456", already_confirmed: false };

function renderFlow(key: string | null = KEY) {
  return renderWithApp(<DavConfirmationFlow />, {
    route: key === null ? "/flow" : `/flow?key=${key}`,
    authenticated: false,
  });
}

describe("confirm a DAV membership", () => {
  it("says the link is invalid without a key", () => {
    renderFlow(null);
    expect(screen.getByRole("heading", { name: "DAV-Mitgliedschaft bestätigen" })).toBeInTheDocument();
    expect(
      screen.getByText("Dieser Link ist ungültig (kein Schlüssel angegeben)."),
    ).toBeInTheDocument();
  });

  it("shows whom it is about and confirms only on request", async () => {
    let confirmed = 0;
    server.use(
      http.get(api(URL), () => HttpResponse.json(MEMBER)),
      http.post(api(URL), () => {
        confirmed += 1;
        return HttpResponse.json(MEMBER);
      }),
    );
    const { user } = renderFlow();

    expect(await screen.findByText("114/00/123456")).toBeInTheDocument();
    expect(confirmed).toBe(0);
    await user.click(screen.getByRole("button", { name: "Mitgliedschaft bestätigen" }));
    expect(
      await screen.findByText(/Die DAV-Mitgliedschaft von Dora Dav \(114\/00\/123456\) ist bestätigt/),
    ).toBeInTheDocument();
    expect(confirmed).toBe(1);
  });

  it("says so when the office has already confirmed", async () => {
    server.use(http.get(api(URL), () => HttpResponse.json({ ...MEMBER, already_confirmed: true })));
    renderFlow();

    expect(await screen.findByText(/ist bestätigt/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mitgliedschaft bestätigen" })).toBeNull();
  });

  it("reports a refused confirmation and stays on the action", async () => {
    server.use(
      http.get(api(URL), () => HttpResponse.json(MEMBER)),
      http.post(api(URL), () =>
        HttpResponse.json({ detail: "Dieser Bestätigungslink ist abgelaufen." }, { status: 422 }),
      ),
    );
    const { user } = renderFlow();

    await user.click(await screen.findByRole("button", { name: "Mitgliedschaft bestätigen" }));
    expect(await screen.findByText("Dieser Bestätigungslink ist abgelaufen.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mitgliedschaft bestätigen" })).toBeInTheDocument();
  });
});
