// Implements docs/architecture.md §6 (Proof, the new interface: The kit; issue 462): kit one's components and their
// states in jsdom, with Testing Library: Button's six kinds and its waiting state, Pill, Tag, Fit, Track, Field's
// error line, Switch, Segmented's keys and Tabs' panel, Chip's counts, Fold, and Table's rows, ticks, opening and its
// one empty line.

import "@testing-library/jest-dom/vitest";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createElement as h, type ReactElement, useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  Button, Chip, Field, Fit, Fold, KINDS, Pill, STAGES, Segmented, Switch, Table, Tabs, Tag, Track, drawsCount,
} from "../src/kit";

let box: HTMLElement | null = null;

function draw(element: ReactElement): HTMLElement {
  box = render(element).container;
  return box;
}

function one(selector: string): HTMLElement {
  const found = box!.querySelector<HTMLElement>(selector);
  if (!found) throw new Error(`nothing matches ${selector}`);
  return found;
}

function all(selector: string): HTMLElement[] {
  return [...box!.querySelectorAll<HTMLElement>(selector)];
}

afterEach(() => {
  cleanup();
  box = null;
});

describe("Button", () => {
  it("draws each of the six kinds as a button of its class", () => {
    draw(h("div", null, ...KINDS.map((kind) => h(Button, { key: kind, kind }, kind))));
    const buttons = screen.getAllByRole("button");
    expect(buttons.map((b) => b.className)).toEqual(KINDS.map((kind) => `btn ${kind}`));
    for (const b of buttons) expect(b).toHaveAttribute("type", "button");
    expect(KINDS).toEqual(["filled", "tonal", "outlined", "quiet", "ink", "danger"]);
  });

  it("while waiting keeps its label, shows a spinner, ignores a click and stays focusable", async () => {
    const user = userEvent.setup();
    const clicked = vi.fn();
    draw(h(Button, { kind: "filled", waiting: true, onClick: clicked }, "Send"));
    const button = screen.getByRole("button", { name: "Send" });
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toBeEnabled();
    expect(button).toHaveTextContent(/^Send$/);
    expect(button.querySelector(".spin")).toHaveAttribute("aria-hidden", "true");
    await user.click(button);
    expect(clicked).not.toHaveBeenCalled();
    expect(button).toHaveFocus();
  });

  it("waits while the promise its click returned is open, and starts it once however often it is clicked", async () => {
    const user = userEvent.setup();
    let settle: () => void = () => undefined;
    const started = vi.fn(() => new Promise<void>((done) => { settle = done; }));
    draw(h(Button, { onClick: started }, "Tailor"));
    const button = screen.getByRole("button", { name: "Tailor" });
    expect(button).not.toHaveAttribute("aria-busy");
    await user.click(button);
    await user.click(button);
    await user.click(button);
    expect(started).toHaveBeenCalledTimes(1);
    expect(button).toHaveAttribute("aria-busy", "true");
    await act(async () => settle());
    expect(button).not.toHaveAttribute("aria-busy");
    await user.click(button);
    expect(started).toHaveBeenCalledTimes(2);
  });

  it("a disabled button is disabled, an icon button square and a small one small", () => {
    draw(h("div", null, h(Button, { disabled: true }, "No"), h(Button, { icon: true, "aria-label": "Close" }, "×"),
             h(Button, { size: "sm" }, "Small")));
    expect(screen.getByRole("button", { name: "No" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Close" })).toHaveClass("icon");
    expect(screen.getByRole("button", { name: "Small" })).toHaveClass("sm");
  });
});

describe("Pill, Tag and Fit", () => {
  it("draws a pill in its tone and a tag outlined", () => {
    draw(h("div", null, h(Pill, { tone: "go" }, "Apply"), h(Pill, null, "Skip"), h(Tag, null, "Remote")));
    expect(all(".pill").map((p) => [p.className, p.textContent])).toEqual([["pill go", "Apply"], ["pill", "Skip"]]);
    expect(one(".tag")).toHaveTextContent("Remote");
  });

  it("says fit 86% with its bar, green at 65 and over, amber under 55, nothing without a value", () => {
    draw(h("div", null, h(Fit, { value: 86 }), h(Fit, { value: 60 }), h(Fit, { value: 41.6 }), h(Fit, { value: null })));
    const fits = all(".fit");
    expect(fits.map((f) => f.textContent)).toEqual(["fit 86%", "fit 60%", "fit 42%"]);
    expect(fits.map((f) => f.className)).toEqual(["fit hi", "fit", "fit lo"]);
    expect(fits[0]!.style.getPropertyValue("--v")).toBe("86%");
  });
});

describe("Track", () => {
  it("fills the stations before the current one and says the current step in words under it", () => {
    draw(h(Track, { at: 2 }));
    expect(all("li").map((li) => li.className)).toEqual(["done", "done", "now", "", "", ""]);
    expect(one(".track-word")).toHaveTextContent(/^Stage 3 of 6: Tailored$/);
    expect(one("ol")).toHaveAttribute("aria-hidden", "true");
  });

  it("marks a station that waits for him, and every station done at Sent", () => {
    draw(h("div", null, h(Track, { at: 4, hold: true }), h(Track, { at: 5 })));
    const [held, sent] = all("ol");
    expect([...held!.children].map((li) => li.className)[4]).toBe("hold");
    expect(all(".track-word")[0]!.className).toBe("track-word hold");
    expect([...sent!.children].every((li) => li.className === "done")).toBe(true);
  });

  it("names every step in full, the current one aria-current", () => {
    draw(h(Track, { at: 1, full: true }));
    expect(all(".step").map((s) => s.textContent)).toEqual([...STAGES]);
    expect(screen.getByRole("list", { name: "Stage: Triaged, 2 of 6" })).toBeInTheDocument();
    expect(one("[aria-current=step]")).toHaveTextContent("Triaged");
  });

  it("pops the new station's dot when it advances, and only then", async () => {
    const user = userEvent.setup();
    function Play() {
      const [at, setAt] = useState(1);
      return h("div", null, h(Track, { at }), h("button", { onClick: () => setAt((n) => n + 1) }, "next"));
    }
    draw(h(Play));
    expect(all("li.pop")).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "next" }));
    expect(all("li").map((li) => li.className)).toEqual(["done", "done", "now pop", "", "", ""]);
  });
});

describe("Field", () => {
  it("ties its error to the control and clears it on the next key", async () => {
    const user = userEvent.setup();
    function Form() {
      const [value, setValue] = useState("");
      return h(Field, { label: "Company", value, onChange: setValue, error: "Write the company's name.", hint: "As written." });
    }
    draw(h(Form));
    const input = screen.getByLabelText("Company");
    expect(input).toBeInvalid();
    expect(input).toHaveAccessibleDescription("As written. Write the company's name.");
    await user.type(input, "N");
    expect(all(".error")).toHaveLength(0);
    expect(input).not.toHaveAttribute("aria-invalid");
    expect(input).toHaveValue("N");
  });

  it("shows a new error from the caller again", async () => {
    const user = userEvent.setup();
    function Form() {
      const [error, setError] = useState<string | null>(null);
      const [value, setValue] = useState("");
      return h("div", null, h(Field, { label: "Email", value, onChange: setValue, error }),
               h("button", { onClick: () => setError("That isn't an email address.") }, "check"));
    }
    draw(h(Form));
    expect(all(".error")).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "check" }));
    expect(one(".error")).toHaveTextContent("That isn't an email address.");
  });

  it("draws a box of text and a list to pick from", () => {
    draw(h("div", null,
      h(Field, { as: "textarea", label: "Why?", value: "", onChange: () => undefined }),
      h(Field, { as: "select", label: "Pick", value: "b", onChange: () => undefined,
                 options: [{ value: "a", label: "A" }, { value: "b", label: "B" }] })));
    expect(screen.getByLabelText("Why?")).toHaveClass("input");
    expect(screen.getByLabelText("Pick")).toHaveValue("b");
  });
});

describe("Switch", () => {
  it("is a switch named by its words, turned by a click on it or on them, and by Space", async () => {
    const user = userEvent.setup();
    function Turn() {
      const [on, setOn] = useState(false);
      return h(Switch, { checked: on, onChange: setOn }, "Fill by itself");
    }
    draw(h(Turn));
    const button = screen.getByRole("switch", { name: "Fill by itself" });
    expect(button).not.toBeChecked();
    await user.click(button);
    expect(button).toBeChecked();
    await user.click(screen.getByText("Fill by itself"));
    expect(button).not.toBeChecked();
    button.focus();
    await user.keyboard(" ");
    expect(button).toBeChecked();
  });

  it("a disabled switch doesn't turn", async () => {
    const user = userEvent.setup();
    const turned = vi.fn();
    draw(h(Switch, { checked: false, onChange: turned, disabled: true }, "Not here yet"));
    await user.click(screen.getByRole("switch", { name: "Not here yet" }));
    expect(turned).not.toHaveBeenCalled();
  });
});

const ITEMS = [
  { key: "review", label: "Review", count: 4 }, { key: "form", label: "Form" }, { key: "off", label: "Off", disabled: true },
  { key: "page", label: "Page" },
];

function Picker({ tabs = false, heard }: { tabs?: boolean; heard?: (key: string) => void }) {
  const [value, setValue] = useState("review");
  const change = (key: string) => {
    heard?.(key);
    setValue(key);
  };
  return h("div", null, h("button", null, "before"),
    tabs
      ? h(Tabs, { label: "The application", items: ITEMS, value, onChange: change, children: (key: string) => `Pane ${key}` })
      : h(Segmented, { label: "The application", items: ITEMS, value, onChange: change }));
}

function tab(name: string): HTMLElement {
  return screen.getByRole("tab", { name: new RegExp(`^${name}`) });
}

describe("Segmented", () => {
  it("is a named tablist, its count in the tab, and Tab lands on the selected tab alone", async () => {
    const user = userEvent.setup();
    draw(h(Picker));
    expect(screen.getByRole("tablist", { name: "The application" })).toBeInTheDocument();
    expect(screen.getAllByRole("tab").map((t) => [t.textContent, t.getAttribute("aria-selected")])).toEqual([
      ["Review4", "true"], ["Form", "false"], ["Off", "false"], ["Page", "false"],
    ]);
    expect(within(tab("Review")).getByText("4")).toHaveClass("n");
    await user.click(screen.getByRole("button", { name: "before" }));
    await user.tab();
    expect(tab("Review")).toHaveFocus();
    await user.tab();
    expect(document.body).toHaveFocus();
  });

  it("moves with the arrow keys, Home and End, selecting the tab it moves to and focusing it, past a disabled one", async () => {
    const user = userEvent.setup();
    draw(h(Picker));
    await user.click(tab("Review"));
    for (const [key, name] of [["{ArrowRight}", "Form"], ["{ArrowRight}", "Page"], ["{ArrowRight}", "Review"],
                               ["{End}", "Page"], ["{Home}", "Review"], ["{ArrowLeft}", "Page"]] as const) {
      await user.keyboard(key);
      await waitFor(() => expect(tab(name)).toHaveFocus());
      expect(tab(name)).toHaveAttribute("aria-selected", "true");
    }
  });

  it("selects on a click, a disabled tab not at all, and tells the caller only of a change", async () => {
    const user = userEvent.setup();
    const heard = vi.fn();
    draw(h(Picker, { heard }));
    await user.click(tab("Review"));
    expect(heard).not.toHaveBeenCalled();
    await user.click(tab("Form"));
    expect(tab("Form")).toHaveAttribute("aria-selected", "true");
    await user.click(tab("Off"));
    expect(tab("Off")).toHaveAttribute("aria-selected", "false");
    expect(heard.mock.calls).toEqual([["form"]]);
  });

  it("names no panel when it has none", () => {
    draw(h(Picker));
    for (const t of screen.getAllByRole("tab")) expect(t).not.toHaveAttribute("aria-controls");
  });

  it("Tabs labels its panel by the selected tab and draws it anew on a change", async () => {
    const user = userEvent.setup();
    draw(h(Picker, { tabs: true }));
    const panel = screen.getByRole("tabpanel");
    expect(panel).toHaveTextContent("Pane review");
    expect(panel).toHaveAccessibleName("Review4");
    expect(tab("Review")).toHaveAttribute("aria-controls", panel.id);
    await user.click(tab("Review"));
    await user.keyboard("{ArrowRight}");
    await waitFor(() => expect(screen.getByRole("tabpanel")).toHaveTextContent("Pane form"));
    const next = screen.getByRole("tabpanel");
    expect(next).not.toBe(panel);
    expect(next).toHaveAccessibleName("Form");
    expect(tab("Form")).toHaveFocus();
  });
});

describe("Chip", () => {
  it("draws a count of zero only on the pressed chip", () => {
    expect([drawsCount(0, false), drawsCount(0, true), drawsCount(3, false), drawsCount(null, true)])
      .toEqual([false, true, true, false]);
    draw(h("div", null,
      h(Chip, { pressed: false, onPress: () => undefined, count: 0 }, "Years"),
      h(Chip, { pressed: true, onPress: () => undefined, count: 0 }, "Remote"),
      h(Chip, { pressed: false, onPress: () => undefined, count: 3 }, "Sponsor")));
    expect(all(".chip").map((c) => [c.textContent, c.getAttribute("aria-pressed")])).toEqual([
      ["Years", "false"], ["Remote0", "true"], ["Sponsor3", "false"],
    ]);
  });

  it("turns on a click", async () => {
    const user = userEvent.setup();
    const pressed = vi.fn();
    draw(h(Chip, { pressed: false, onPress: pressed }, "Remote"));
    await user.click(screen.getByRole("button", { name: "Remote" }));
    expect(pressed).toHaveBeenCalledWith(true);
  });
});

describe("Fold", () => {
  it("is the browser's details, closed unless asked open", () => {
    draw(h("div", null, h(Fold, { summary: "Why" }, "Because."), h(Fold, { summary: "More", open: true }, "Open.")));
    const [closed, open] = all("details");
    expect(closed).toHaveClass("fold");
    expect((closed as HTMLDetailsElement).open).toBe(false);
    expect((open as HTMLDetailsElement).open).toBe(true);
    expect(closed!.querySelector("summary")).toHaveTextContent("Why");
  });
});

describe("Table", () => {
  const columns = [{ key: "company", label: "Company" }, { key: "role", label: "Role" }, { key: "cost", label: "Cost", align: "right" as const }];
  const rows = [
    { key: "1", cells: { company: "Northwind Labs", role: "Engineer", cost: "$0.42" } },
    { key: "2", cells: { company: "Ramp", role: "AI Engineer", cost: "$0.38" } },
  ];

  it("shows one line when it is empty, never a lone header", () => {
    draw(h(Table, { label: "Sent", columns, rows: [], empty: "Nothing was sent this week." }));
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryAllByRole("columnheader")).toHaveLength(0);
    expect(all("p").map((p) => p.textContent)).toEqual(["Nothing was sent this week."]);
  });

  it("titles each row by its first cell and names the others by their column, for the phone's cards", () => {
    draw(h(Table, { label: "Postings", columns, rows, empty: "None." }));
    expect(screen.getByRole("table", { name: "Postings" })).toBeInTheDocument();
    expect(screen.getAllByRole("columnheader").map((t) => t.textContent)).toEqual(["Company", "Role", "Cost"]);
    const cells = all("tbody tr:first-child td");
    expect(cells.map((c) => [c.className, c.getAttribute("data-l"), c.textContent])).toEqual([
      ["first", null, "Northwind Labs"], ["", "Role", "Engineer"], ["r", "Cost", "$0.42"],
    ]);
    expect(all("tr[tabindex]")).toHaveLength(0);
  });

  it("opens a row on a click or Enter, its tick box ticks it and opens nothing, and a ticked row is marked", async () => {
    const user = userEvent.setup();
    const opened = vi.fn();
    function Ticks() {
      const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set(["2"]));
      return h(Table, { label: "Postings", columns, rows, empty: "None.", onOpen: opened, ticked,
                        onTick: (key: string, on: boolean) => {
                          const next = new Set(ticked);
                          if (on) next.add(key); else next.delete(key);
                          setTicked(next);
                        } });
    }
    draw(h(Ticks));
    const [first, second] = all("tbody tr");
    expect(first!.tabIndex).toBe(0);
    expect(second!.className).toBe("click ticked");
    await user.click(screen.getByText("Northwind Labs"));
    expect(opened).toHaveBeenLastCalledWith("1");
    second!.focus();
    await user.keyboard("{Enter}");
    expect(opened).toHaveBeenLastCalledWith("2");
    const tick = screen.getByRole("checkbox", { name: "Tick Northwind Labs" });
    await user.click(tick);
    expect(opened).toHaveBeenCalledTimes(2);
    expect(all("tbody tr")[0]!.className).toBe("click ticked");
  });
});
