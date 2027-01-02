// Implements docs/architecture.md §6 (Proof, the new interface: The workspace; docs/console/workspace.md). Tailor
// again, from the header or History: the same question Tonight's Tailor asks (docs/console/tonight.md), through the
// Ask with its range, "Tailor a page for <company>?", what a tailor does, and Version to start from, the page's own
// version chosen and sent only when the user picks another; then "Tailoring queued.".

import { useEffect, useId, useState } from "react";
import { Ask } from "../../kit/Ask";
import { toast } from "../../kit/Toast";
import { LET_CHOOSE, TAILOR_LINE, TAILOR_QUEUED, VERSION_LABEL, VERSIONS, tailorBody, tailorTitle } from "../tonight/rows";
import type { Read } from "./model";

export function TailorAsk({ read, open, onClose }: { readonly read: Read; readonly open: boolean; readonly onClose: () => void }) {
  const id = useId();
  const [version, setVersion] = useState(read.variant ?? "");
  useEffect(() => {
    if (open) setVersion(read.variant ?? "");
  }, [open, read.variant]);
  const versions = (
    <label htmlFor={id} className="ws-version">
      {VERSION_LABEL}{" "}
      <select id={id} className="input" value={version} onChange={(e) => setVersion(e.target.value)}>
        {read.variant ? null : <option value="">{LET_CHOOSE}</option>}
        {VERSIONS.map(([v, words]) => <option key={v} value={v}>{`${v}, ${words}`}</option>)}
      </select>
    </label>
  );
  return (
    <Ask open={open} onClose={onClose} action="tailor" body={tailorBody({ id: read.posting_id, variant: read.variant }, version)}
         title={tailorTitle(read)} go="Tailor" lines={[TAILOR_LINE, versions]} onDone={() => toast(TAILOR_QUEUED)} data-k="ask" />
  );
}
