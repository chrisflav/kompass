import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { api, http, HttpResponse, server } from "../../../test/server";
import { renderRoute, renderWithApp } from "../../../test/utils";
import { ExcursionRegistrationFlow } from "./ExcursionRegistration";

const KEY = "EINLADUNG";
const URL = `/api/members/public/excursion-registration/${KEY}`;
const DATA = {
  prename: "Mia",
  excursion: "Hüttentour",
  place: "Allgäu",
  begin: "2026-02-14T08:00:00Z",
  end: "2026-02-16T18:00:00Z",
  description: "Zwei Tage auf der Hütte.",
  leaders: ["Lea Tester"],
  deadline: "2026-02-10T18:00:00Z",
  question: "Essenswünsche?",
  consent_text: "",
  full: false,
  status: "pending",
  answer: "",
  consent: false,
};

function renderFlow(key: string | null = KEY) {
  return renderWithApp(<ExcursionRegistrationFlow />, {
    route: key === null ? "/flow" : `/flow?key=${key}`,
    authenticated: false,
  });
}

describe("register for an excursion by link", () => {
  it("says the link is invalid without a key", () => {
    renderFlow(null);
    expect(screen.getByRole("heading", { name: "Anmeldung zur Ausfahrt" })).toBeInTheDocument();
    expect(
      screen.getByText("Dieser Link ist ungültig (kein Schlüssel angegeben)."),
    ).toBeInTheDocument();
  });

  it("is the page the links open", async () => {
    server.use(http.get(api(URL), () => HttpResponse.json(DATA)));
    renderRoute(`/freizeit/anmelden?key=${KEY}`, { authenticated: false });
    expect(await screen.findByText("Hüttentour")).toBeInTheDocument();
  });

  it("shows the excursion and registers with the answer only on request", async () => {
    const bodies: unknown[] = [];
    server.use(
      http.get(api(URL), () => HttpResponse.json(DATA)),
      http.post(api(URL), async ({ request }) => {
        const body = (await request.json()) as { answer: string };
        bodies.push(body);
        return HttpResponse.json({ ...DATA, status: "registered", answer: body.answer });
      }),
    );
    const { user } = renderFlow();

    expect(await screen.findByText(/Hallo Mia/)).toBeInTheDocument();
    expect(screen.getByText(/Leitung: Lea Tester/)).toBeInTheDocument();
    expect(screen.getByText("Zwei Tage auf der Hütte.")).toBeInTheDocument();
    expect(screen.queryByRole("status")).toBeNull();
    expect(bodies).toEqual([]);
    await user.type(screen.getByLabelText("Essenswünsche?"), "vegetarisch");
    await user.click(screen.getByRole("button", { name: "Ich nehme teil" }));
    expect(await screen.findByText("Du bist angemeldet.")).toBeInTheDocument();
    expect(bodies).toEqual([{ attending: true, answer: "vegetarisch", consent: false }]);
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.getByRole("button", { name: "Antwort ändern" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Anmeldung zurückziehen" }));
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[1]).toEqual({ attending: false, answer: "vegetarisch", consent: false });
  });

  it("registers only with the consent ticked when the excursion asks for it", async () => {
    const asking = { ...DATA, question: "", consent_text: "Meine Eltern sind einverstanden." };
    const bodies: unknown[] = [];
    server.use(
      http.get(api(URL), () => HttpResponse.json(asking)),
      http.post(api(URL), async ({ request }) => {
        const body = (await request.json()) as { attending: boolean; consent: boolean };
        bodies.push(body);
        return HttpResponse.json({
          ...asking,
          status: body.attending ? "registered" : "declined",
          consent: body.attending && body.consent,
        });
      }),
    );
    const { user } = renderFlow();

    const consent = await screen.findByRole("checkbox", {
      name: "Meine Eltern sind einverstanden.",
    });
    expect(consent).toBeRequired();
    expect(consent).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Ich nehme teil" })).toBeDisabled();
    await user.click(consent);
    await user.click(screen.getByRole("button", { name: "Ich nehme teil" }));
    expect(await screen.findByText("Du bist angemeldet.")).toBeInTheDocument();
    expect(bodies).toEqual([{ attending: true, answer: "", consent: true }]);
    expect(consent).toBeChecked();

    // Withdrawing takes the consent back, as the server says.
    await user.click(screen.getByRole("button", { name: "Anmeldung zurückziehen" }));
    expect(await screen.findByText("Du hast abgesagt.")).toBeInTheDocument();
    expect(consent).not.toBeChecked();
  });

  it("declines an excursion without a question, place or leaders", async () => {
    const bare = { ...DATA, question: "", place: "", description: "", leaders: [] };
    server.use(
      http.get(api(URL), () => HttpResponse.json(bare)),
      http.post(api(URL), () => HttpResponse.json({ ...bare, status: "declined" })),
    );
    const { user } = renderFlow();

    await user.click(await screen.findByRole("button", { name: "Ich nehme nicht teil" }));
    expect(await screen.findByText("Du hast abgesagt.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ich nehme nicht teil" })).toBeNull();
    expect(screen.getByRole("button", { name: "Ich nehme teil" })).toBeInTheDocument();
    expect(screen.queryByText(/Leitung/)).toBeNull();
  });

  it("says when the excursion is full", async () => {
    server.use(http.get(api(URL), () => HttpResponse.json({ ...DATA, full: true })));
    renderFlow();

    expect(await screen.findByText("Die Ausfahrt ist leider ausgebucht.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ich nehme teil" })).toBeDisabled();
  });

  it("lets a registered member change their answer when the excursion is full", async () => {
    server.use(
      http.get(api(URL), () =>
        HttpResponse.json({ ...DATA, full: true, status: "registered", answer: "vegan" }),
      ),
    );
    renderFlow();

    expect(await screen.findByText("Du bist angemeldet.")).toBeInTheDocument();
    expect(screen.queryByText("Die Ausfahrt ist leider ausgebucht.")).toBeNull();
    expect(screen.getByLabelText("Essenswünsche?")).toHaveValue("vegan");
    expect(screen.getByRole("button", { name: "Antwort ändern" })).toBeEnabled();
  });

  it("shows why a link does not work (404, closed)", async () => {
    server.use(
      http.get(api(URL), () =>
        HttpResponse.json({ detail: "Die Anmeldung ist geschlossen." }, { status: 422 }),
      ),
    );
    renderFlow();
    expect(await screen.findByText("Die Anmeldung ist geschlossen.")).toBeInTheDocument();
  });

  it("reports a refused answer and stays on the page", async () => {
    server.use(
      http.get(api(URL), () => HttpResponse.json(DATA)),
      http.post(api(URL), () =>
        HttpResponse.json({ detail: "Zu viele Anfragen." }, { status: 429 }),
      ),
    );
    const { user } = renderFlow();

    await user.click(await screen.findByRole("button", { name: "Ich nehme teil" }));
    expect(await screen.findByText(/Zu viele Anfragen/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ich nehme teil" })).toBeInTheDocument();
  });
});
