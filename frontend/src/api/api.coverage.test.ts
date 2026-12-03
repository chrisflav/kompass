import { afterEach, describe, expect, it, vi } from "vitest";

import { defaultChoice, selectOptions, type ActivityEnums } from "./activityEnums";
import { API_BASE, mediaUrl } from "./client";
import { ApiError, downloadArtifact } from "./http";
import { api, http, HttpResponse, server } from "../test/server";

const enums: ActivityEnums = {
  difficulty: [
    { value: 1, label: "leicht", default: false },
    { value: 2, label: "mittel", default: true },
  ],
  weekday: [
    { value: 0, label: "Montag", default: false },
    { value: 1, label: "Dienstag", default: false },
  ],
  empty: [],
};

describe("activity enum helpers", () => {
  it("preselects the option the backend marks as default", () => {
    expect(defaultChoice(enums, "difficulty")).toBe(2);
  });

  it("falls back to the first option when none is marked", () => {
    expect(defaultChoice(enums, "weekday")).toBe(0);
  });

  it("preselects nothing for a field without options or one the payload lacks", () => {
    expect(defaultChoice(enums, "empty")).toBe("");
    expect(defaultChoice(enums, "ljp_goal")).toBe("");
  });

  it("offers no select options for a field the payload lacks", () => {
    expect(selectOptions(enums, "ljp_goal")).toEqual([]);
    expect(selectOptions<number>(enums, "weekday")).toEqual([
      { value: 0, label: "Montag" },
      { value: 1, label: "Dienstag" },
    ]);
  });
});

describe("mediaUrl", () => {
  it("resolves a media path against the API host", () => {
    expect(mediaUrl("/media/a.jpg")).toBe(`${API_BASE}/media/a.jpg`);
  });

  it("leaves an absolute URL alone", () => {
    expect(mediaUrl("https://cdn.example.org/a.jpg")).toBe("https://cdn.example.org/a.jpg");
    expect(mediaUrl("http://cdn.example.org/a.jpg")).toBe("http://cdn.example.org/a.jpg");
  });
});

describe("ApiError edge cases", () => {
  it("falls back to the raw message for an untranslated validation type", () => {
    const detail = { detail: [{ type: "uuid_parsing", loc: ["body", "id"], msg: "Bad UUID" }] };
    expect(ApiError.messageFor(422, detail)).toBe("id: Bad UUID");
  });

  it("uses a generic sentence when a validation item has neither type nor message", () => {
    const detail = { detail: [{ msg: "" }] };
    expect(ApiError.messageFor(422, detail)).toBe("Ungültige Eingabe.");
    expect(new ApiError(422, detail).fieldErrors).toEqual({});
  });

  it("explains a 404 and a 413 without a body", () => {
    expect(ApiError.messageFor(404, null)).toBe("Nicht gefunden.");
    expect(ApiError.messageFor(413, null)).toBe("Die Datei ist zu groß.");
  });
});

describe("downloadArtifact without a usable filename header", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("names the file 'download' when Content-Disposition carries no filename", async () => {
    Object.defineProperty(URL, "createObjectURL", {
      configurable: true,
      writable: true,
      value: () => "blob:kompass/2",
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      configurable: true,
      writable: true,
      value: () => undefined,
    });
    const anchors: HTMLAnchorElement[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      anchors.push(this);
    });
    server.use(
      http.get(api("/api/x"), () =>
        HttpResponse.json({}, { headers: { "Content-Disposition": "attachment" } }),
      ),
    );

    await downloadArtifact("/api/x");
    expect(anchors[0].download).toBe("download");
  });
});
