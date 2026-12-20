import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { api, http, HttpResponse, server } from "../test/server";
import { renderWithApp } from "../test/utils";
import { InlineTable } from "./inline";
import { AddPicker, DownloadButton, Field, MultiSelect, SearchableSelect, Select } from "./ui";

const OPTIONS = [
  { value: 1, label: "Klettergruppe" },
  { value: 2, label: "Jugendleiter" },
  { value: 3, label: "Bouldergruppe" },
];

/** The dropdown panel these three widgets share. */
const dropdown = () => within(document.querySelector(".ms-dropdown") as HTMLElement);

describe("MultiSelect", () => {
  function Harness({ initial = [] as number[] }) {
    const [selected, setSelected] = useState(initial);
    return (
      <>
        <span data-testid="value">{selected.join(",")}</span>
        <MultiSelect options={OPTIONS} selected={selected} onChange={setSelected} />
      </>
    );
  }

  it("adds and removes values through the dropdown", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });

    await user.click(screen.getByRole("button", { name: "+ Auswählen…" }));
    await user.click(dropdown().getByRole("button", { name: "Jugendleiter" }));
    expect(screen.getByTestId("value")).toHaveTextContent("2");

    // The dropdown stays open for a second pick, and a selected entry is ticked
    // and toggles back off.
    expect(dropdown().getByRole("button", { name: /Jugendleiter/ }).textContent).toContain("✓");
    await user.click(dropdown().getByRole("button", { name: /Jugendleiter/ }));
    expect(screen.getByTestId("value")).toHaveTextContent("");
  });

  it("removes a value from its badge", async () => {
    const { user } = renderWithApp(<Harness initial={[1, 2]} />, { authenticated: false });
    const badge = screen.getByText("Klettergruppe").closest(".ms-badge") as HTMLElement;
    await user.click(within(badge).getByRole("button"));
    expect(screen.getByTestId("value")).toHaveTextContent("2");
  });

  it("keeps its picks on a click on its field's caption or a badge", async () => {
    function InField() {
      const [selected, setSelected] = useState([1, 2]);
      return (
        <>
          <span data-testid="value">{selected.join(",")}</span>
          <Field group label="Gruppen">
            <MultiSelect options={OPTIONS} selected={selected} onChange={setSelected} />
          </Field>
        </>
      );
    }
    const { user } = renderWithApp(<InField />, { authenticated: false });
    const group = screen.getByRole("group", { name: "Gruppen" });
    const badges = within(group.querySelector(".ms-badges") as HTMLElement);

    await user.click(screen.getByText("Gruppen"));
    await user.click(badges.getByText("Klettergruppe"));
    await user.click(badges.getByText("Jugendleiter"));
    expect(screen.getByTestId("value")).toHaveTextContent("1,2");
    expect(document.querySelector(".ms-dropdown")).toBeNull();

    // Each badge's × names what it removes.
    await user.click(badges.getByRole("button", { name: "Klettergruppe entfernen" }));
    expect(screen.getByTestId("value")).toHaveTextContent("2");
  });

  it("shows the raw id for a value the options no longer contain, and can still remove it", async () => {
    const onChange = vi.fn();
    const { user } = renderWithApp(
      <MultiSelect options={OPTIONS} selected={[99]} onChange={onChange} />,
      { authenticated: false },
    );
    // A group the user may not see is still shown as selected, not dropped.
    expect(screen.getByText("99")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "99 entfernen" }));
    expect(onChange).toHaveBeenCalledWith([]);
    // The screen reader notice falls back to the raw id too.
    expect(screen.getByRole("status")).toHaveTextContent("99 entfernt");
  });

  it("filters the options and says so when nothing matches", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: "+ Auswählen…" }));

    await user.type(dropdown().getByPlaceholderText("Suchen…"), "boulder");
    expect(dropdown().getByRole("button", { name: "Bouldergruppe" })).toBeInTheDocument();
    expect(dropdown().queryByRole("button", { name: "Jugendleiter" })).not.toBeInTheDocument();

    await user.clear(dropdown().getByPlaceholderText("Suchen…"));
    await user.type(dropdown().getByPlaceholderText("Suchen…"), "gibtesnicht");
    expect(dropdown().getByText("Keine Einträge.")).toBeInTheDocument();
  });

  it("closes on a click outside", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: "+ Auswählen…" }));
    expect(document.querySelector(".ms-dropdown")).toBeInTheDocument();
    await user.click(document.body);
    await waitFor(() => expect(document.querySelector(".ms-dropdown")).toBeNull());
  });
  it("focuses the search box within the click that opens it", () => {
    // A phone brings up its keyboard only for focus given while the tap is
    // still being handled, so the box must have it once the click returns —
    // not on a later render. A browser refuses focus on a hidden element
    // (jsdom grants it), so model that too: the panel must not mount hidden.
    const realFocus = HTMLInputElement.prototype.focus;
    HTMLInputElement.prototype.focus = function (...args) {
      const panel = this.closest(".ms-dropdown") as HTMLElement | null;
      if (panel?.style.visibility === "hidden") return;
      return realFocus.apply(this, args);
    };
    try {
      renderWithApp(<Harness />, { authenticated: false });
      fireEvent.click(screen.getByRole("button", { name: "+ Auswählen…" }));
      expect(dropdown().getByPlaceholderText("Suchen…")).toHaveFocus();
    } finally {
      HTMLInputElement.prototype.focus = realFocus;
    }
  });

  it("clears the search after a pick and keeps the cursor in it", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: "+ Auswählen…" }));
    const search = dropdown().getByPlaceholderText("Suchen…");

    await user.keyboard("boulder");
    await user.click(dropdown().getByRole("button", { name: "Bouldergruppe" }));
    expect(screen.getByTestId("value")).toHaveTextContent("3");
    expect(search).toHaveValue("");
    expect(search).toHaveFocus();
    // Every option is back for the next search.
    expect(dropdown().getByRole("button", { name: "Jugendleiter" })).toBeInTheDocument();
  });

  it("turns its button into Suche schließen while the search is open", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    const toggle = screen.getByRole("button", { name: "+ Auswählen…" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");

    await user.click(toggle);
    expect(toggle).toHaveTextContent("Suche schließen");
    expect(toggle).toHaveAttribute("aria-expanded", "true");

    await user.click(toggle);
    expect(document.querySelector(".ms-dropdown")).toBeNull();
    expect(toggle).toHaveTextContent("+ Auswählen…");
  });

  it("closes on Escape from the search box or an option, focusing its button", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: "+ Auswählen…" }));
    await user.keyboard("{Escape}");
    expect(document.querySelector(".ms-dropdown")).toBeNull();
    const toggle = screen.getByRole("button", { name: "+ Auswählen…" });
    expect(toggle).toHaveFocus();

    // Tabbed onto an option, Escape still closes and the focus goes back.
    await user.keyboard("{Enter}");
    await user.tab();
    expect(dropdown().getByRole("button", { name: "Klettergruppe" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(document.querySelector(".ms-dropdown")).toBeNull();
    expect(toggle).toHaveFocus();
  });

  it("lets you type straight into the search box", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: "+ Auswählen…" }));

    const search = dropdown().getByPlaceholderText("Suchen…");
    expect(search).toHaveFocus();
    // The point of the focus: typing filters without clicking the box first.
    await user.keyboard("boulder");
    expect(search).toHaveValue("boulder");
    expect(dropdown().queryByRole("button", { name: "Jugendleiter" })).not.toBeInTheDocument();
  });

  it("does not pull focus back when the panel is re-placed", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: "+ Auswählen…" }));
    const search = dropdown().getByPlaceholderText("Suchen…") as HTMLInputElement;
    search.blur();

    // A scroll or a resize re-places the panel. Focusing again there would
    // yank the caret back out of wherever the user had moved it.
    act(() => window.dispatchEvent(new Event("resize")));
    await waitFor(() => expect(search).not.toHaveFocus());
  });

  it("opens upward when an on-screen keyboard has shrunk the visual viewport", async () => {
    // Anchor sits near the bottom of a normal-height window: with the full
    // window height available below it, the panel would drop down as usual.
    const rect = vi
      .spyOn(HTMLElement.prototype, "getBoundingClientRect")
      .mockReturnValue({ top: 670, bottom: 700, left: 10, right: 210, width: 200, height: 30 } as DOMRect);
    const visualViewport = {
      height: 400,
      offsetTop: 0,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    };
    const original = window.visualViewport;
    Object.defineProperty(window, "visualViewport", { value: visualViewport, configurable: true });
    try {
      const { user } = renderWithApp(<Harness />, { authenticated: false });
      await user.click(screen.getByRole("button", { name: "+ Auswählen…" }));
      const panel = document.querySelector(".ms-dropdown") as HTMLElement;
      // A keyboard shrinks the *visible* viewport but not `window.innerHeight`,
      // so without accounting for it the panel would be placed behind the
      // keyboard. Anchored from the bottom instead, it stays visible.
      expect(panel.style.bottom).not.toBe("");
      expect(panel.style.top).toBe("");
    } finally {
      Object.defineProperty(window, "visualViewport", { value: original, configurable: true });
      rect.mockRestore();
    }
  });
});

describe("MultiSelect double-click", () => {
  it("toggles only once on a double-click", async () => {
    function Harness() {
      const [selected, setSelected] = useState<number[]>([]);
      return (
        <>
          <span data-testid="value">{selected.join(",")}</span>
          <MultiSelect options={OPTIONS} selected={selected} onChange={setSelected} />
        </>
      );
    }
    const { user } = renderWithApp(<Harness />);
    await user.click(screen.getByRole("button", { name: "+ Auswählen…" }));
    await user.dblClick(dropdown().getByRole("button", { name: "Jugendleiter" }));
    expect(screen.getByTestId("value")).toHaveTextContent("2");
    expect(screen.getByRole("status")).toHaveTextContent("Jugendleiter ausgewählt");
    // Selected, the option's name carries its tick.
    await user.click(dropdown().getByRole("button", { name: /^Jugendleiter/ }));
    expect(screen.getByRole("status")).toHaveTextContent("Jugendleiter entfernt");
  });
});

describe("AddPicker", () => {
  function Harness() {
    const [rows, setRows] = useState<string[]>([]);
    const taken = new Set(rows);
    return (
      <>
        <ul>
          {rows.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
        <AddPicker
          label="Teilnehmende hinzufügen"
          options={OPTIONS.filter((o) => !taken.has(o.label))}
          onAdd={(o) => setRows((prev) => [...prev, o.label])}
        />
      </>
    );
  }

  it("keeps the search open after a pick, cleared, and moves it down with the button", async () => {
    // jsdom has no layout: the button sits 40px lower for every row above it.
    const rect = vi
      .spyOn(HTMLElement.prototype, "getBoundingClientRect")
      .mockImplementation(function (this: HTMLElement) {
        const top = 100 + 40 * document.querySelectorAll("li").length;
        return {
          top,
          bottom: top + 30,
          left: 10,
          right: 210,
          width: 200,
          height: 30,
        } as DOMRect;
      });
    const { user } = renderWithApp(<Harness />);
    await user.click(screen.getByRole("button", { name: "+ Teilnehmende hinzufügen" }));
    const panel = document.querySelector(".ms-dropdown") as HTMLElement;
    expect(panel.style.top).toBe("134px");

    const search = dropdown().getByPlaceholderText("Suchen…");
    await user.keyboard("kletter");
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    expect(screen.getByRole("listitem")).toHaveTextContent("Klettergruppe");
    expect(search).toHaveValue("");
    expect(search).toHaveFocus();
    expect(dropdown().queryByRole("button", { name: "Klettergruppe" })).toBeNull();
    expect(panel.style.top).toBe("174px");

    await user.click(screen.getByRole("button", { name: "Suche schließen" }));
    expect(document.querySelector(".ms-dropdown")).toBeNull();
    rect.mockRestore();
  });

  it("ignores the second click of a double-click, which lands on the next entry", async () => {
    const { user } = renderWithApp(<Harness />);
    await user.click(screen.getByRole("button", { name: "+ Teilnehmende hinzufügen" }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    // The next entry has moved up under the pointer when the second click lands.
    fireEvent.click(dropdown().getByRole("button", { name: "Jugendleiter" }), { detail: 2 });
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Klettergruppe"]);
    // A screen reader hears what the pick did.
    expect(screen.getByRole("status")).toHaveTextContent("Klettergruppe hinzugefügt");
    // A deliberate click afterwards still adds.
    await user.click(dropdown().getByRole("button", { name: "Jugendleiter" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });
});

describe("SearchableSelect (list filter)", () => {
  function Harness() {
    const [value, setValue] = useState("");
    return (
      <>
        <span data-testid="value">{value}</span>
        <SearchableSelect
          label="Gruppe"
          value={value}
          onChange={setValue}
          options={OPTIONS.map((o) => ({ value: String(o.value), label: o.label }))}
        />
      </>
    );
  }

  it("reads 'alle' until something is picked", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    const trigger = screen.getByRole("button", { name: /Gruppe:/ });
    expect(trigger).toHaveTextContent("alle");
    expect(trigger).not.toHaveClass("active");

    await user.click(trigger);
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    expect(screen.getByTestId("value")).toHaveTextContent("1");
    expect(screen.getByRole("button", { name: /Gruppe:/ })).toHaveClass("active");
  });

  it("clears back to 'alle' through the first option", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: /Gruppe:/ }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));

    await user.click(screen.getByRole("button", { name: /Gruppe:/ }));
    await user.click(dropdown().getByRole("button", { name: /alle/ }));
    expect(screen.getByTestId("value")).toHaveTextContent("");
  });

  it("forgets the search term when the dropdown is reopened", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: /Gruppe:/ }));
    await user.type(dropdown().getByPlaceholderText("Suchen…"), "boulder");
    await user.click(dropdown().getByRole("button", { name: "Bouldergruppe" }));

    await user.click(screen.getByRole("button", { name: /Gruppe:/ }));
    expect(dropdown().getByPlaceholderText("Suchen…")).toHaveValue("");
    expect(dropdown().getByRole("button", { name: /Jugendleiter/ })).toBeInTheDocument();
  });
  it("focuses the search box as soon as the dropdown opens", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: /Gruppe:/ }));
    expect(dropdown().getByPlaceholderText("Suchen…")).toHaveFocus();
  });

  it("calls onOpen only when the dropdown opens, not again when it closes", async () => {
    const onOpen = vi.fn();
    function WithOpen() {
      const [value, setValue] = useState("");
      return (
        <SearchableSelect
          label="Gruppe"
          value={value}
          onChange={setValue}
          onOpen={onOpen}
          options={OPTIONS.map((o) => ({ value: String(o.value), label: o.label }))}
        />
      );
    }
    const { user } = renderWithApp(<WithOpen />, { authenticated: false });
    const trigger = screen.getByRole("button", { name: /Gruppe:/ });

    await user.click(trigger);
    expect(onOpen).toHaveBeenCalledTimes(1);

    await user.click(trigger);
    expect(document.querySelector(".ms-dropdown")).toBeNull();
    // Closing does not re-run the "opened" notification.
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

});

describe("AnchoredDropdown — layout changes from elsewhere on the page", () => {
  /** jsdom has no ResizeObserver; stand in for a browser that does. */
  let observers: FakeResizeObserver[] = [];
  class FakeResizeObserver {
    cb: ResizeObserverCallback;
    constructor(cb: ResizeObserverCallback) {
      this.cb = cb;
      observers.push(this);
    }
    observe() {}
    unobserve() {}
    disconnect() {
      observers = observers.filter((o) => o !== this);
    }
    fire() {
      this.cb([] as unknown as ResizeObserverEntry[], this as unknown as ResizeObserver);
    }
  }

  it("re-places the panel when a ResizeObserver reports a layout change", async () => {
    const original = globalThis.ResizeObserver;
    globalThis.ResizeObserver = FakeResizeObserver;
    // Where the trigger sits; a row added above it moves it down.
    let triggerTop = 100;
    const rect = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      () =>
        ({
          top: triggerTop,
          bottom: triggerTop + 30,
          left: 20,
          right: 320,
          width: 300,
          height: 30,
          x: 20,
          y: triggerTop,
          toJSON: () => ({}),
        }) as DOMRect,
    );
    try {
      function Harness() {
        const [value, setValue] = useState("");
        return (
          <SearchableSelect
            label="Gruppe"
            value={value}
            onChange={setValue}
            options={OPTIONS.map((o) => ({ value: String(o.value), label: o.label }))}
          />
        );
      }
      const { user } = renderWithApp(<Harness />, { authenticated: false });
      await user.click(screen.getByRole("button", { name: /Gruppe:/ }));
      const panel = document.querySelector(".ms-dropdown") as HTMLElement;
      expect(panel.style.top).toBe("134px");
      expect(observers).toHaveLength(1);

      // Nothing re-renders and no scroll or resize event fires: only the observer sees the move.
      triggerTop = 160;
      expect(panel.style.top).toBe("134px");
      act(() => observers[0].fire());
      expect(panel.style.top).toBe("194px");
    } finally {
      rect.mockRestore();
      globalThis.ResizeObserver = original;
    }
  });
});

describe("Select (form single-select)", () => {
  function Harness({ allowEmpty = false }) {
    const [value, setValue] = useState("");
    return (
      <>
        <span data-testid="value">{value}</span>
        <Select
          value={value}
          onChange={setValue}
          options={OPTIONS}
          placeholder="— keine —"
          allowEmpty={allowEmpty}
          emptyLabel="— keine —"
        />
      </>
    );
  }

  it("shows the placeholder until a value is picked", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    expect(screen.getByRole("button", { name: /— keine —/ })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /— keine —/ }));
    await user.click(dropdown().getByRole("button", { name: "Jugendleiter" }));

    // Numeric option values are handed back as strings, like a native <select>.
    expect(screen.getByTestId("value")).toHaveTextContent("2");
    expect(screen.getByRole("button", { name: /Jugendleiter/ })).toBeInTheDocument();
  });

  it("offers a clear option only when allowEmpty is set", async () => {
    const plain = renderWithApp(<Harness />, { authenticated: false });
    await plain.user.click(screen.getByRole("button", { name: /— keine —/ }));
    expect(dropdown().getAllByRole("button")).toHaveLength(OPTIONS.length);
    plain.unmount();

    const { user } = renderWithApp(<Harness allowEmpty />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: /— keine —/ }));
    await user.click(dropdown().getAllByRole("button")[0]);
    expect(screen.getByTestId("value")).toHaveTextContent("");
  });

  it("filters its options too", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: /— keine —/ }));
    await user.type(dropdown().getByPlaceholderText("Suchen…"), "jugend");
    expect(dropdown().getAllByRole("button")).toHaveLength(1);
  });
  it("focuses the search box as soon as the dropdown opens", async () => {
    const { user } = renderWithApp(<Harness />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: /— keine —/ }));
    expect(dropdown().getByPlaceholderText("Suchen…")).toHaveFocus();
  });

});

describe("InlineTable", () => {
  const rows = [{ id: 1, name: "Erika" }];
  const columns = [{ header: "Name", cell: (r: (typeof rows)[number]) => r.name }];

  it("lists rows read-only until the parent is in edit mode", () => {
    renderWithApp(
      <InlineTable
        title="Notfallkontakte"
        rows={rows}
        columns={columns}
        rowKey={(r) => r.id}
        editing={false}
        onDelete={vi.fn()}
        onAdd={vi.fn()}
      />,
      { authenticated: false },
    );
    expect(screen.getByRole("heading", { name: "Notfallkontakte" })).toBeInTheDocument();
    expect(screen.getByText("Erika")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Entfernen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Hinzufügen/ })).not.toBeInTheDocument();
  });

  it("shows the add and remove actions while editing", async () => {
    const onDelete = vi.fn();
    const onAdd = vi.fn();
    const { user } = renderWithApp(
      <InlineTable
        title="Notfallkontakte"
        rows={rows}
        columns={columns}
        rowKey={(r) => r.id}
        editing
        onDelete={onDelete}
        onAdd={onAdd}
        addLabel="Notfallkontakt"
      />,
      { authenticated: false },
    );
    await user.click(screen.getByRole("button", { name: "+ Notfallkontakt" }));
    expect(onAdd).toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Entfernen" }));
    expect(onDelete).toHaveBeenCalledWith(rows[0]);
  });

  it("renders the legacy inline add area below the table", () => {
    renderWithApp(
      <InlineTable
        title="Belege"
        rows={rows}
        columns={columns}
        rowKey={(r) => r.id}
        editing
        renderAdd={() => <p>Neuer Beleg</p>}
      />,
      { authenticated: false },
    );
    expect(screen.getByText("Neuer Beleg")).toBeInTheDocument();
    // No onDelete → no actions column at all.
    expect(screen.queryByRole("button", { name: "Entfernen" })).not.toBeInTheDocument();
  });

  it("shows its own empty text instead of a header-only table", () => {
    renderWithApp(
      <InlineTable
        title="Ausbildungen"
        rows={[]}
        columns={columns}
        rowKey={(r: { id: number }) => r.id}
        editing={false}
        empty="Keine Ausbildungen erfasst."
      />,
      { authenticated: false },
    );
    expect(screen.getByText("Keine Ausbildungen erfasst.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});

describe("DownloadButton", () => {
  it("reports a failed download as a toast rather than silently doing nothing", async () => {
    server.use(
      http.get(api("/api/members/documents/groups/5/checklist"), () =>
        HttpResponse.json({ detail: "members.view_group" }, { status: 403 }),
      ),
    );
    const { user } = renderWithApp(
      <DownloadButton path="/api/members/documents/groups/5/checklist">
        Checkliste (pdf)
      </DownloadButton>,
    );

    await user.click(screen.getByRole("button", { name: "Checkliste (pdf)" }));
    expect(await screen.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();
    // The button becomes usable again once the attempt is over.
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Checkliste (pdf)" })).toBeEnabled(),
    );
  });

  it("posts the body it was given for a generated document", async () => {
    Object.defineProperty(URL, "createObjectURL", {
      configurable: true,
      writable: true,
      value: () => "blob:x",
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      configurable: true,
      writable: true,
      value: () => {},
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    let body: unknown = null;
    server.use(
      http.post(api("/api/members/documents/members/list"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({});
      }),
    );
    const { user } = renderWithApp(
      <DownloadButton
        path="/api/members/documents/members/list"
        method="POST"
        body={{ ids: [1] }}
        filename="Liste.pdf"
      >
        Liste (pdf)
      </DownloadButton>,
    );

    await user.click(screen.getByRole("button", { name: "Liste (pdf)" }));
    await waitFor(() => expect(body).toEqual({ ids: [1] }));
  });
});
