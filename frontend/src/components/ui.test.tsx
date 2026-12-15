import { useState } from "react";
import { act, render, renderHook, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { hoveredValue } from "../test/css";
import {
  Button,
  ConfirmProvider,
  DataTable,
  formatDate,
  Modal,
  Select,
  SuggestInput,
  useConfirmDialog,
  useRowSelection,
} from "./ui";

describe("formatDate", () => {
  it("renders an ISO date in German", () => {
    expect(formatDate("2011-05-04")).toBe("4.5.2011");
  });

  it("renders an em dash for a missing value", () => {
    expect(formatDate(null)).toBe("—");
    expect(formatDate(undefined)).toBe("—");
    expect(formatDate("")).toBe("—");
  });

  it("passes an unparseable value through rather than showing 'Invalid Date'", () => {
    expect(formatDate("nicht-ein-datum")).toBe("nicht-ein-datum");
  });

  it("handles a full timestamp", () => {
    expect(formatDate("2026-08-30T10:15:00Z")).toBe("30.8.2026");
  });
});

describe("Button", () => {
  it("keeps each variant's own colour under the pointer", () => {
    render(
      <>
        <Button>Speichern</Button>
        <Button variant="ghost">Zurück</Button>
        <Button variant="danger">Löschen</Button>
      </>,
    );
    const hovered = (name: string) =>
      hoveredValue(screen.getByRole("button", { name }), "background");
    expect(hovered("Speichern")).toBe("var(--accent-hover)");
    expect(hovered("Zurück")).toBe("var(--accent-weak)");
    expect(hovered("Löschen")).toBe("var(--danger-hover)");
  });
});

describe("useRowSelection", () => {
  it("starts empty", () => {
    const { result } = renderHook(() => useRowSelection<number>());
    expect(result.current.count).toBe(0);
  });

  it("toggles a single key on and off", () => {
    const { result } = renderHook(() => useRowSelection<number>());
    act(() => result.current.toggle(1));
    expect(result.current.selected.has(1)).toBe(true);
    act(() => result.current.toggle(1));
    expect(result.current.selected.has(1)).toBe(false);
  });

  it("selects all, then clears all on a second toggle", () => {
    const { result } = renderHook(() => useRowSelection<number>());
    act(() => result.current.toggleAll([1, 2, 3]));
    expect(result.current.count).toBe(3);
    act(() => result.current.toggleAll([1, 2, 3]));
    expect(result.current.count).toBe(0);
  });

  it("selects all when only some are already selected", () => {
    const { result } = renderHook(() => useRowSelection<number>());
    act(() => result.current.toggle(2));
    act(() => result.current.toggleAll([1, 2, 3]));
    expect(result.current.count).toBe(3);
  });

  it("clears the selection outright", () => {
    const { result } = renderHook(() => useRowSelection<number>());
    act(() => result.current.toggleAll([1, 2]));
    act(() => result.current.clear());
    expect(result.current.count).toBe(0);
  });
});

describe("DataTable selection", () => {
  const rows = [
    { id: 1, name: "Anna" },
    { id: 2, name: "Bernd" },
  ];
  const columns = [{ header: "Name", cell: (r: (typeof rows)[number]) => r.name }];

  function Harness({ onRowClick }: { onRowClick?: (r: (typeof rows)[number]) => void }) {
    const selection = useRowSelection<number>();
    return (
      <>
        <span data-testid="count">{selection.count}</span>
        <DataTable
          rows={rows}
          rowKey={(r) => r.id}
          columns={columns}
          onRowClick={onRowClick}
          selection={{
            selected: selection.selected as Set<string | number>,
            onToggle: (k) => selection.toggle(Number(k)),
            onToggleAll: (keys) => selection.toggleAll(keys.map(Number)),
          }}
        />
      </>
    );
  }

  it("renders no checkbox column when selection is not configured", () => {
    render(<DataTable rows={rows} rowKey={(r) => r.id} columns={columns} />);
    expect(screen.queryByLabelText("Zeile auswählen")).not.toBeInTheDocument();
  });

  it("selects a row without opening it", async () => {
    const user = userEvent.setup();
    const onRowClick = vi.fn();
    render(<Harness onRowClick={onRowClick} />);

    await user.click(screen.getAllByLabelText("Zeile auswählen")[0]);

    expect(screen.getByTestId("count")).toHaveTextContent("1");
    // Clicking the checkbox must not also navigate into the row.
    expect(onRowClick).not.toHaveBeenCalled();
  });

  it("select-all ticks every row checkbox", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByLabelText("Alle auswählen"));
    expect(screen.getByTestId("count")).toHaveTextContent("2");
    for (const box of screen.getAllByLabelText("Zeile auswählen")) {
      expect(box).toBeChecked();
    }
  });

  it("shows the empty state instead of a header-only table", () => {
    render(<DataTable rows={[]} rowKey={(r: { id: number }) => r.id} columns={[]} empty="Nichts da." />);
    expect(screen.getByText("Nichts da.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});

describe("Modal", () => {
  it("closes on a backdrop click but not on a click inside the dialog", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const { container } = render(
      <Modal title="Titel" onClose={onClose}>
        <p>Inhalt</p>
      </Modal>,
    );
    // Rendered through a portal, so it is not inside `container`.
    expect(container).toBeEmptyDOMElement();

    await user.click(screen.getByText("Inhalt"));
    expect(onClose).not.toHaveBeenCalled();

    await user.click(document.querySelector(".modal-backdrop")!);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("exposes a labelled dialog and a close button", () => {
    render(
      <Modal title="Neue Gruppe" onClose={vi.fn()}>
        <p>x</p>
      </Modal>,
    );
    expect(screen.getByRole("dialog", { name: "Neue Gruppe" })).toBeInTheDocument();
    expect(screen.getByLabelText("Schließen")).toBeInTheDocument();
  });

  it("does not submit the page form it is rendered from", async () => {
    const user = userEvent.setup();
    const outer = vi.fn((e: React.FormEvent) => e.preventDefault());
    const inner = vi.fn((e: React.FormEvent) => e.preventDefault());
    // Several detail pages render a modal from inside their own <form>. The
    // portal breaks the DOM nesting, but React still replays events along the
    // component tree — so submitting the dialog used to also save the page.
    render(
      <form onSubmit={outer}>
        <Modal title="Passwort setzen" onClose={vi.fn()}>
          <form onSubmit={inner}>
            <button type="submit">Speichern</button>
          </form>
        </Modal>
      </form>,
    );

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(inner).toHaveBeenCalledTimes(1);
    expect(outer).not.toHaveBeenCalled();
  });
});

describe("AnchoredDropdown placement", () => {
  it("flips the dropdown above the trigger when there is no room below", async () => {
    const user = userEvent.setup();
    render(<Select value="" onChange={vi.fn()} options={[{ value: 1, label: "Eins" }]} />);
    const trigger = screen.getByRole("button", { name: /Auswählen/ });
    const anchor = trigger.closest(".searchselect") as HTMLElement;
    // Near the bottom of a tall page: nothing fits below, plenty fits above.
    vi.spyOn(anchor, "getBoundingClientRect").mockReturnValue({
      top: 760,
      bottom: 780,
      left: 10,
      right: 210,
      width: 200,
      height: 20,
      x: 10,
      y: 760,
      toJSON: () => {},
    } as DOMRect);

    await user.click(trigger);

    const panel = document.querySelector(".ms-dropdown") as HTMLElement;
    expect(panel.style.bottom).not.toBe("");
    expect(panel.style.top).toBe("");
  });
});

describe("useConfirmDialog", () => {
  function Harness({ onResult }: { onResult: (v: boolean) => void }) {
    const confirm = useConfirmDialog();
    return (
      <button
        type="button"
        onClick={async () =>
          onResult(await confirm({ message: "Wirklich löschen?", confirmLabel: "Löschen", danger: true }))
        }
      >
        Löschen
      </button>
    );
  }

  it("resolves true when confirmed", async () => {
    const user = userEvent.setup();
    const onResult = vi.fn();
    render(
      <ConfirmProvider>
        <Harness onResult={onResult} />
      </ConfirmProvider>,
    );
    await user.click(screen.getByRole("button", { name: "Löschen" }));
    expect(screen.getByText("Wirklich löschen?")).toBeInTheDocument();

    // Both the trigger and the dialog's confirm read "Löschen", so scope the
    // query to the dialog.
    const dialog = within(screen.getByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Löschen" }));
    await vi.waitFor(() => expect(onResult).toHaveBeenCalledWith(true));
  });

  it("resolves false when cancelled, and closes", async () => {
    const user = userEvent.setup();
    const onResult = vi.fn();
    render(
      <ConfirmProvider>
        <Harness onResult={onResult} />
      </ConfirmProvider>,
    );
    await user.click(screen.getByRole("button", { name: "Löschen" }));
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(onResult).toHaveBeenCalledWith(false);
    expect(screen.queryByText("Wirklich löschen?")).not.toBeInTheDocument();
  });
});

describe("SuggestInput", () => {
  function Harness({ onSubmit }: { onSubmit: () => void }) {
    const [v, setV] = useState("");
    return (
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit();
        }}
      >
        <label>
          Hersteller
          <SuggestInput value={v} onChange={setV} suggestions={["Beal", "Edelrid", "Petzl"]} />
        </label>
      </form>
    );
  }
  const panel = () => document.querySelector(".ms-dropdown");

  it("filters as one types, walks the list by keys and takes the marked entry", async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    render(<Harness onSubmit={submit} />);
    const input = screen.getByLabelText("Hersteller");
    await user.type(input, "e");
    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual(["Beal", "Edelrid", "Petzl"]);
    await user.keyboard("{ArrowDown}{ArrowDown}{ArrowUp}{ArrowUp}");
    expect(screen.getByRole("option", { name: "Petzl" })).toHaveAttribute("aria-selected", "true");
    // The input names the list and the marked entry, which a screen reader reads out.
    const list = document.getElementById(input.getAttribute("aria-controls")!);
    expect(list).toHaveAttribute("role", "listbox");
    expect(input).toHaveAttribute("aria-activedescendant", screen.getByRole("option", { name: "Petzl" }).id);
    await user.keyboard("{Enter}");
    expect(input).toHaveValue("Petzl");
    expect(panel()).toBeNull();
    expect(submit).not.toHaveBeenCalled();
  });

  it("keeps the marked entry in sight as the arrow keys walk the list", async () => {
    const user = userEvent.setup();
    const seen: string[] = [];
    const scroll = vi
      .spyOn(HTMLElement.prototype, "scrollIntoView")
      .mockImplementation(function (this: HTMLElement) {
        seen.push(this.textContent ?? "");
      });
    render(<Harness onSubmit={() => {}} />);
    await user.click(screen.getByLabelText("Hersteller"));
    await user.keyboard("{ArrowDown}{ArrowDown}{ArrowDown}{ArrowDown}");
    expect(seen).toEqual(["Beal", "Edelrid", "Petzl", "Beal"]);
    expect(scroll).toHaveBeenLastCalledWith({ block: "nearest" });
    scroll.mockRestore();
  });

  it("closes on Escape and outside, and leaves Enter to the form when nothing is marked", async () => {
    const user = userEvent.setup();
    const submit = vi.fn();
    render(<Harness onSubmit={submit} />);
    const input = screen.getByLabelText("Hersteller");
    await user.click(input);
    expect(panel()).not.toBeNull();
    await user.keyboard("{Escape}");
    expect(panel()).toBeNull();
    await user.type(input, "Ed");
    await user.click(document.body);
    expect(panel()).toBeNull();
    await user.type(input, "{Enter}");
    expect(submit).toHaveBeenCalledOnce();
    await user.type(input, "x{Tab}");
    expect(panel()).toBeNull();
  });
});
