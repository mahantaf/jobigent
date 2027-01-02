// Implements docs/architecture.md §6 (Proof, the new interface: Tonight's actions; docs/console/tonight.md). Record as
// sent with its day (issue 932): the classic Apply dialog's Sent on, today by default and never later, asked wherever
// Proof records a send from outside Applications (Tonight's row menu, the workspace's header and Postings' page block).
// Applications' own Record dialog asks the same day beside How it went out. A refusal shows above the buttons and
// clears on the user's next edit; sample mode closes and says nothing was sent.

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { SAMPLE_WRITE, UNREACHABLE, send } from "../../api/client";
import { afterAction } from "../../api/queries";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { toast } from "../../kit/Toast";
import { DateField } from "../applications/Dialogs";
import { EMPTY, RECORD_LINE } from "../applications/model";
import { RECORDED, today } from "./rows";

/** The dialog's title: "Record as sent: Northwind Labs". */
export function sentOnTitle(company: string | null | undefined): string {
  return `Record as sent: ${company || "this application"}`;
}

export function SentOnDialog({ open, onClose, application, company, quiet = false, onDone }: {
  readonly open: boolean; readonly onClose: () => void; readonly application: number | null;
  readonly company: string | null | undefined;
  /** No toast: the fill bar's green says it instead (issue 472). */
  readonly quiet?: boolean;
  readonly onDone?: () => void;
}) {
  const client = useQueryClient();
  const [day, setDay] = useState(today());
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    setDay(today());
    setError(null);
  }, [open]);
  const save = async () => {
    if (application === null) return;
    if (!day) {
      setError(EMPTY.sent);
      return;
    }
    try {
      await send("post", "/api/applications/{application_id}/sent", { path: { application_id: application }, body: { date: day } });
    } catch (e) {
      const said = e instanceof Error && e.message ? e.message : UNREACHABLE;
      if (said === SAMPLE_WRITE) {
        onClose();
        toast(SAMPLE_WRITE);
      } else setError(said);
      return;
    }
    onClose();
    if (!quiet) toast(RECORDED);
    onDone?.();
    void afterAction(client);
  };
  return (
    <Dialog open={open} onClose={onClose} title={sentOnTitle(company)} error={error} onEdit={() => setError(null)}
            data-k="sent-on"
            footer={(
              <>
                <Button kind="quiet" onClick={onClose}>Not now</Button>
                <Button kind="filled" onClick={save} data-go="">Record as sent</Button>
              </>
            )}>
      <p className="dlg-line">{RECORD_LINE}</p>
      <DateField label="Sent on" value={day} onChange={setDay} />
    </Dialog>
  );
}
