import { screen, within } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";

import { api, http, HttpResponse, server, useMe } from "../../test/server";
import { renderRoute } from "../../test/utils";

// The workspace is a lazily loaded chunk; load it once up front so its cold
// import does not eat into the first test's budget for finding the page.
beforeAll(async () => {
  await import("../../kompassRoutes");
}, 60_000);

const ALL_MESSAGES_KEY = "mailer:messages:all";

const MESSAGE_BRIEF = {
  id: 4,
  subject: "Sommerfahrt",
  sent: false,
  recipients: "Klettergruppe",
  created_by: { id: 7, name: "Hannah Beckers" },
  created_at: "2026-05-01T10:00:00Z",
};

const OLD = {
  ...MESSAGE_BRIEF,
  id: 2,
  subject: "Herbstfahrt 2024",
  sent: true,
  created_at: "2024-09-01T10:00:00Z",
};

const MESSAGE = {
  id: 4,
  subject: "Sommerfahrt",
  content: "Bitte anmelden.",
  sent: false,
  recipients: "Klettergruppe",
  created_by: { id: 7, name: "Hannah Beckers" },
  created: "2026-05-01T10:00:00Z",
  to_groups: [{ id: 5, name: "Klettergruppe" }],
  to_members: [],
  to_freizeit: null,
  reply_to: [],
  reply_to_email_address: [],
};

function messageBase() {
  server.use(
    http.get(api("/api/members/"), () => HttpResponse.json([{ id: 7, name: "Hannah Beckers" }])),
    http.get(api("/api/mailer/recipient-groups"), () =>
      HttpResponse.json([{ id: 5, name: "Klettergruppe" }]),
    ),
    http.get(api("/api/members/excursions"), () =>
      HttpResponse.json([{ id: 3, code: "F26-01", name: "Skifreizeit" }]),
    ),
    http.get(api("/api/mailer/email-addresses"), () =>
      HttpResponse.json([
        { id: 2, name: "jugend", email: "jugend@example.org", external_email: "", internal_only: true },
      ]),
    ),
  );
}

/** A browser that refuses sessionStorage entirely, reading and writing. */
function refuseSessionStorage() {
  const realGet = Storage.prototype.getItem;
  const realSet = Storage.prototype.setItem;
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(function (this: Storage, key) {
    if (this === sessionStorage) throw new DOMException("denied", "SecurityError");
    return realGet.call(this, key);
  });
  return vi
    .spyOn(Storage.prototype, "setItem")
    .mockImplementation(function (this: Storage, key, value) {
      if (this === sessionStorage) throw new DOMException("denied", "SecurityError");
      realSet.call(this, key, value);
    });
}

describe("mailer — Nachrichten without storage", () => {
  it("still lists the messages and loads the older ones when the browser refuses storage", async () => {
    messageBase();
    const requested: (string | null)[] = [];
    server.use(
      http.get(api("/api/mailer/messages"), ({ request }) => {
        const since = new URL(request.url).searchParams.get("since");
        requested.push(since);
        return HttpResponse.json(since ? [MESSAGE_BRIEF] : [MESSAGE_BRIEF, OLD]);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    const setItem = refuseSessionStorage();

    // Unreadable storage means the default window of 12 months.
    expect(await screen.findByText("Sommerfahrt")).toBeInTheDocument();
    expect(screen.queryByText("Herbstfahrt 2024")).not.toBeInTheDocument();
    expect(requested[0]).not.toBeNull();

    // The older messages still come for this page, though not for the session.
    await user.click(screen.getByRole("button", { name: "Ältere Nachrichten laden" }));
    expect(await screen.findByText("Herbstfahrt 2024")).toBeInTheDocument();
    expect(requested[requested.length - 1]).toBeNull();
    expect(setItem).toHaveBeenCalledWith(ALL_MESSAGES_KEY, "1");
    vi.restoreAllMocks();
    expect(sessionStorage.getItem(ALL_MESSAGES_KEY)).toBeNull();
  });
});

describe("mailer — attachments when the network fails", () => {
  it("names the file and the network error when an upload cannot reach the server", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    messageBase();
    let submitted = false;
    server.use(
      http.get(api("/api/mailer/messages"), () => HttpResponse.json([MESSAGE_BRIEF])),
      http.post(api("/api/mailer/messages"), () => HttpResponse.json(MESSAGE)),
      http.post(api("/api/mailer/messages/4/attachments"), () => HttpResponse.error()),
      http.post(api("/api/mailer/messages/4/submit"), () => {
        submitted = true;
        return HttpResponse.json({ ...MESSAGE, send_state: "queued" });
      }),
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages");

    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));
    await user.type(await screen.findByLabelText("Betreff"), "Sommerfahrt");
    await user.type(screen.getByLabelText("Inhalt"), "Bitte anmelden.");
    await user.click(screen.getByRole("tab", { name: "Anhänge" }));
    await user.click(await screen.findByRole("button", { name: "+ Anhang" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.upload(
      dialog.getByLabelText(/^Datei/),
      new File(["x"], "Programm.pdf", { type: "application/pdf" }),
    );
    await user.click(dialog.getByRole("button", { name: "Hinzufügen" }));

    await user.click(screen.getByRole("button", { name: "Senden" }));
    const confirmText = await screen.findByText("Nachricht jetzt an alle Empfänger*innen versenden?");
    await user.click(
      within(confirmText.closest(".modal") as HTMLElement).getByRole("button", {
        name: "Bestätigen",
      }),
    );

    // The file is named, with the network error after it.
    expect(
      await screen.findByText(/„Programm\.pdf“: Keine Verbindung zum Server/),
    ).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
    expect(submitted).toBe(false);
  });
});

describe("sendPollInterval", () => {
  it("looks less often the longer a message stays on its way out", async () => {
    const { sendPollInterval } = await import("./messages");
    expect(sendPollInterval(0)).toBe(1000);
    expect(sendPollInterval(29)).toBe(1000);
    expect(sendPollInterval(30)).toBe(2000);
    expect(sendPollInterval(90)).toBe(8000);
    expect(sendPollInterval(1000)).toBe(30_000);
  });
});
