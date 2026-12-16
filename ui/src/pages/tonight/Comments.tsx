// Implements docs/architecture.md §6 (Proof, the new interface: Tonight's actions; docs/console/tonight.md, The
// review's comments). The row menu's The review's comments (issue 998, Robin, Dec 6, item 24: "keep them here but I
// may need a model for it in the tonight page"): a dialog over Tonight with the review's comments of the row's page
// (workspace/ReviewComments.tsx), read from GET /api/applications/{id} as it opens, with Open full page, to the
// workspace's Review tab whose Back returns to Tonight, and Close. Tonight stays as it was behind it.

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { queryOptions } from "../../api/queries";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { addressOf } from "../workspace/model";
import { ReviewComments } from "../workspace/ReviewComments";
import type { Row } from "./model";
import { FROM_TONIGHT } from "./rows";

/** The dialog's title: "The review's comments on Northwind Labs's page". */
export function commentsTitle(row: Pick<Row, "company">): string {
  return row.company ? `The review's comments on ${row.company}'s page` : "The review's comments";
}

function Body({ application }: { readonly application: number }) {
  const read = useQuery(queryOptions("application", { applicationId: application }));
  if (read.data !== undefined) return <ReviewComments read={read.data} level={3} />;
  return read.error ? (
    <p className="dlg-line" role="alert" data-comments-failed="">
      {read.error.message}{" "}
      <Button kind="outlined" size="sm" onClick={() => void read.refetch()}>Try again</Button>
    </p>
  ) : <p className="dlg-line soft" role="status">Loading the review.</p>;
}

export function CommentsDialog({ application, row, onClose }: {
  readonly application: number | null; readonly row: Pick<Row, "company">; readonly onClose: () => void;
}) {
  const navigate = useNavigate();
  const [shown, setShown] = useState<number | null>(application);     // kept while the dialog leaves
  if (application !== null && application !== shown) setShown(application);
  return (
    <Dialog open={application !== null} onClose={onClose} title={commentsTitle(row)} width="wide" data-k="comments"
            footer={(
              <>
                <Button kind="quiet" onClick={onClose}>Close</Button>
                {shown !== null ? (
                  <Button kind="filled" onClick={() => navigate(addressOf(shown, "review"), FROM_TONIGHT)} data-comments-full="">
                    Open full page
                  </Button>
                ) : null}
              </>
            )}>
      {shown !== null ? <Body application={shown} /> : null}
    </Dialog>
  );
}
