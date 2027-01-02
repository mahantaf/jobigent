// Implements docs/architecture.md §6 (Proof, the new interface: Tonight, the side column; docs/console/tonight.md).
// Watch: each alarm standing now, in the words Notifications gives it (GET /api/tonight's `watch`, issue 2076), a fold
// that opens to the very block Notifications opens (notifications/Opened.tsx): what happened, what happens if the user does
// nothing, its items and its buttons, read only as it opens, which marks it read. One is open at a time; the opened one
// keeps its place, its text typed and its focus while its items are fixed, and stays until the user closes it though the alarm
// is over. It holds none of the page's filled button, and a workspace opened from here goes back to Tonight.

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { QUERIES } from "../../api/queries";
import { Fold } from "../../kit/Fold";
import { Pill, Tag } from "../../kit/Marks";
import { useMarkRead } from "../../notifications/Bell";
import { NOTHING_TO_DO, type Notifications } from "../../notifications/model";
import { type Kept, drawn, keep, readId } from "../notifications/model";
import { OpenedNote } from "../notifications/Opened";
import type { WatchAlarm } from "./model";
import { FROM_TONIGHT } from "./rows";

const nothing = () => undefined;

function OpenAlarm({ alarm, at, title, region }: { readonly alarm: WatchAlarm; readonly at: string;
                                                   readonly title: string; readonly region: string }) {
  const client = useQueryClient();
  const mark = useMarkRead();
  const marked = useRef<string | null>(null);              // once each, so a refused write isn't sent again by itself
  useEffect(() => {
    if (marked.current === alarm.id) return;
    marked.current = alarm.id;
    const held = client.getQueriesData<Notifications>({ queryKey: QUERIES.notifications.key });
    if (held.some(([, reply]) => reply?.notifications.some((n) => n.id === alarm.id && n.read))) return;
    mark.mutate([alarm.id]);
  }, [alarm.id, client, mark]);
  return (
    <OpenedNote from={FROM_TONIGHT.state.from} id={readId(at, alarm.id)} title={alarm.title_said} labelledBy={title}
                region={region} filled={false} onReady={nothing} />
  );
}

function AlarmRow({ alarm, at, onToggle }: {
  readonly alarm: WatchAlarm;
  /** The id it was opened by, while it is open. */
  readonly at: string | null;
  readonly onToggle: (open: boolean) => void;
}) {
  const id = useId();
  return (
    <li data-alarm={alarm.kind}>
      <Fold open={at !== null} onToggle={onToggle} summary={(
        <>
          <span className={alarm.sev === "bad" ? "dot stop" : "dot wait"} aria-hidden="true" />
          <span className="tn-alarm">
            <b id={`${id}-title`} data-alarm-title="">{alarm.title_said}</b>
            <span className="soft" data-alarm-line="">{alarm.body_said}</span>
            {alarm.acts ? null : <Tag>{NOTHING_TO_DO}</Tag>}
          </span>
        </>
      )}>
        {at !== null ? <OpenAlarm key={at} alarm={alarm} at={at} title={`${id}-title`} region={`${id}-open`} /> : null}
      </Fold>
    </li>
  );
}

export function Watch({ watch }: { readonly watch: readonly WatchAlarm[] }) {
  const [at, setAt] = useState<string | null>(null);
  const kept = useRef<Kept<WatchAlarm> | null>(null);
  kept.current = keep(at, watch, kept.current);
  const opened = kept.current;
  const rows = drawn(watch, opened);
  const heading = useRef<HTMLHeadingElement>(null);

  // A group's id changes as its items are fixed: its row stays the one element, open or closed after.
  const names = useRef(new Map<string, string>());
  const nameOf = (id: string) => names.current.get(id) ?? id;
  if (opened !== null) names.current.set(opened.row.id, nameOf(opened.at));

  const toggle = (alarm: WatchAlarm) => (open: boolean) => {
    if (open === (opened?.row.id === alarm.id)) return;     // the page's own doing: this one closed as another opened
    if (open) {
      setAt(alarm.id);
      return;
    }
    setAt(null);
    if (!watch.some((a) => a.id === alarm.id)) heading.current?.focus({ preventScroll: true });   // it goes as it closes
  };

  return (
    <section className="tn-panel" aria-labelledby="tn-h-watch" data-section="watch">
      <div className="tn-panel-hd">
        <h3 ref={heading} id="tn-h-watch" tabIndex={-1}>Watch</h3>
        {watch.length ? <Pill tone="wait">{watch.length}</Pill> : null}
      </div>
      <div className="tn-panel-bd">
        {rows.length === 0 ? <p className="soft">Nothing to watch.</p> : (
          <ul className="tn-watch">
            {rows.map((alarm) => (
              <AlarmRow key={nameOf(alarm.id)} alarm={alarm} onToggle={toggle(alarm)}
                        at={opened !== null && opened.row.id === alarm.id ? opened.at : null} />
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
