import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { renderWithApp } from "../../../test/utils";
import { Prose } from "./shared";

// Stands in for the KaTeX renderer, so the test sees which chunk was asked for.
vi.mock("./MathMarkdown", () => ({
  default: ({ text }: { text: string }) => <div data-testid="math-renderer">{text}</div>,
}));

const anon = { authenticated: false } as const;

describe("Prose", () => {
  it("renders text without math without fetching KaTeX", async () => {
    const { container } = renderWithApp(<Prose text="Ein **fetter** Absatz." />, anon);
    await waitFor(() => expect(container.querySelector(".prose strong")).not.toBeNull());
    expect(screen.queryByTestId("math-renderer")).toBeNull();
  });

  it("hands text that can hold math to the KaTeX renderer", async () => {
    renderWithApp(<Prose text="Formel $E = mc^2$" />, anon);
    expect(await screen.findByTestId("math-renderer")).toHaveTextContent("Formel $E = mc^2$");
  });
});
