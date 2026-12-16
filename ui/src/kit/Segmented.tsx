// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). Segmented, on Radix's
// Tabs: a tablist with roving focus (§9): Tab lands on the selected tab alone, and Left, Right, Home and End move to a
// tab and select it, focus staying on the tab, a disabled tab skipped and Left and Right wrapping. Moment 8 (§7.1): a
// white pill slides to the selected tab in 180 ms (at once under reduced motion), and Tabs' content fades in over
// 120 ms and does not rise. Sized to its content; when it is wider than its room it scrolls, its cut edge fades, and
// the selected tab scrolls into view. A count beside a tab's words is in the second ink.

import * as Radix from "@radix-ui/react-tabs";
import { type ReactNode, useCallback, useLayoutEffect, useRef } from "react";
import "./kit.css";

export interface SegItem {
  readonly key: string;
  readonly label: ReactNode;
  readonly count?: number | null;
  readonly disabled?: boolean;
}

export interface SegmentedProps {
  /** What the tabs choose between, read out as the tablist's name. */
  readonly label: string;
  readonly items: readonly SegItem[];
  readonly value: string;
  readonly onChange: (key: string) => void;
}

const EDGE = 4;                                          // px of hidden width before an edge fades

function reduced(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** The tablist inside a Radix Tabs root; `panels` says whether the root holds the panels its tabs control. */
function List({ label, items, value, panels }: Omit<SegmentedProps, "onChange"> & { readonly panels: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const pill = useRef<HTMLSpanElement>(null);

  const edges = useCallback(() => {
    const seg = box.current;
    if (!seg) return;
    seg.classList.toggle("fade-r", seg.scrollWidth - seg.clientWidth - seg.scrollLeft > EDGE);
    seg.classList.toggle("fade-l", seg.scrollLeft > EDGE);
  }, []);

  const place = useCallback((scroll: boolean) => {
    const seg = box.current;
    const mark = pill.current;
    if (!seg || !mark) return;
    const tab = seg.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]');
    if (!tab) {
      mark.style.width = "0px";
      return;
    }
    mark.style.transform = `translateX(${tab.offsetLeft}px)`;
    mark.style.width = `${tab.offsetWidth}px`;
    if (!mark.classList.contains("ready")) {
      void mark.offsetWidth;                             // placed once with no transition; it slides from then on
      requestAnimationFrame(() => mark.classList.add("ready"));
    }
    if (scroll && seg.scrollWidth > seg.clientWidth) {
      const left = tab.offsetLeft - EDGE * 7;
      const right = tab.offsetLeft + tab.offsetWidth + EDGE * 7 - seg.clientWidth;
      const to = seg.scrollLeft > left ? left : seg.scrollLeft < right ? right : seg.scrollLeft;
      if (to !== seg.scrollLeft) seg.scrollTo({ left: Math.max(0, to), behavior: reduced() ? "auto" : "smooth" });
    }
    edges();
  }, [edges]);

  useLayoutEffect(() => place(true), [place, value, items]);
  useLayoutEffect(() => {
    const again = () => place(false);
    window.addEventListener("resize", again);
    const watch = typeof ResizeObserver === "function" ? new ResizeObserver(again) : null;
    if (watch && box.current) watch.observe(box.current);
    void document.fonts?.ready.then(again);              // the tabs' widths change once the font lands
    return () => {
      window.removeEventListener("resize", again);
      watch?.disconnect();
    };
  }, [place]);

  return (
    <Radix.List ref={box} className="seg" aria-label={label} onScroll={edges}>
      <span ref={pill} className="seg-pill" aria-hidden="true" />
      {items.map((item) => (
        // A Segmented with no panels names none: Radix's aria-controls would point at an element that isn't there.
        <Radix.Trigger key={item.key} value={item.key} disabled={item.disabled} data-tab={item.key}
                       {...(panels ? {} : { "aria-controls": undefined })}>
          {item.label}
          {item.count !== null && item.count !== undefined ? <span className="n">{item.count}</span> : null}
        </Radix.Trigger>
      ))}
    </Radix.List>
  );
}

/** Radix calls back on a press of the selected tab too, and twice for one press (its mouse down, then the focus that
 * follows, before the caller has drawn the change); the caller hears each change once. */
function useChange(value: string, onChange: (key: string) => void): (key: string) => void {
  const told = useRef(value);
  told.current = value;
  return (key) => {
    if (key === told.current) return;
    told.current = key;
    onChange(key);
  };
}

export function Segmented({ onChange, ...props }: SegmentedProps) {
  const change = useChange(props.value, onChange);
  return (
    <Radix.Root className="seg-root" value={props.value} onValueChange={change}>
      <List {...props} panels={false} />
    </Radix.Root>
  );
}

export interface TabsProps extends SegmentedProps {
  /** The selected tab's content, drawn anew on each change, so it fades in. */
  readonly children: (key: string) => ReactNode;
}

/** A Segmented control and the panel it labels: one Radix panel a tab, only the selected one drawn. */
export function Tabs({ children, onChange, ...props }: TabsProps) {
  const change = useChange(props.value, onChange);
  return (
    <Radix.Root className="tabs" value={props.value} onValueChange={change}>
      <List {...props} panels />
      {props.items.map((item) => (
        <Radix.Content key={item.key} value={item.key} className="seg-panel">
          {item.key === props.value ? children(item.key) : null}
        </Radix.Content>
      ))}
    </Radix.Root>
  );
}
