// Implements docs/architecture.md §6 (Proof, the new interface: The kit, Tailor selected; docs/console/kit.md; issue
// 2079). Tailor selected (N), on Postings and on Tonight's lists: the ticked postings tailored with one yes. Its question
// is GET /api/tailor-all's, free: how many would be tailored, the ones left out and why, the whole list's price at half
// price and now, and what today's budget holds. Yes sends the ones it named to POST /api/tailor-all through the Ask, and
// the toast names every one left out, by the question or by the reply. With none to tailor it says why and asks nothing, and
// past the 50 the route takes it says so. The question stays when the list under it empties (AskHost, issue 2420).

import { UNREACHABLE } from "../api/client";
import { openAsk } from "./AskHost";
import { Button } from "./Button";
import {
  TAILOR_MANY, type TailorForecast, leftOutWords, tailorAllQuestion, tailorAllQuote, tailoredWords, tooManyWords,
} from "./paid";
import { toast } from "./Toast";

export const SELECTED_LINE = "Builds a two page resume for each posting. Every sentence must be backed by your facts.";

/** The page the user is on, without its filters, which a list writes into its address. */
const pageNow = () => window.location.hash.split("?")[0];

export function TailorSelected({ ids, size = "md", onDone }: {
  readonly ids: readonly number[]; readonly size?: "sm" | "md"; readonly onDone: () => void;
}) {
  if (!ids.length) return null;
  const ask = async () => {
    if (ids.length > TAILOR_MANY) {
      toast(tooManyWords(ids.length));
      return;
    }
    const page = pageNow();
    let got: TailorForecast;
    try {
      got = await tailorAllQuestion(ids);
    } catch (e) {
      toast(e instanceof Error && e.message ? e.message : UNREACHABLE);
      return;
    }
    if (got.postings === 0) {
      toast(tailoredWords(0, got.left_out));
      return;
    }
    if (pageNow() !== page) return;          // the user went to another page while it was read
    const n = got.postings, left = got.left_out;
    openAsk({
      action: "tailor-all", body: { posting_ids: got.posting_ids }, title: `Tailor ${n} ${n === 1 ? "page" : "pages"}?`,
      go: n > 1 ? "Tailor all" : "Tailor",
      lines: [SELECTED_LINE,
              ...(left.length ? [`${left.length} of the ${n + left.length} you ticked ${left.length === 1 ? "is" : "are"} left out.`] : []),
              ...leftOutWords(left)],
      price: (_, at) => tailorAllQuote(got, at), ...(n > 1 ? { many: "total" as const } : {}),
      onDone: (reply) => {
        const r = reply as { queued?: number; refused?: TailorForecast["left_out"] };
        toast(tailoredWords(r.queued ?? 0, [...left, ...(r.refused ?? [])]));
        onDone();
      },
      "data-k": "ask",
    });
  };
  return <Button kind="outlined" paid size={size} onClick={ask} data-act="tailor-selected">{`Tailor selected (${ids.length})`}</Button>;
}
