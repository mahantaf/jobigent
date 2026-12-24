// Implements docs/architecture.md §6 (Proof, the new interface: Postings, The workspace, Form; docs/console/postings.md,
// docs/console/workspace.md), issue 1129, with no browser: Unarchive's paid color and its free line only when it reads
// again, a copy never asked a price, the Why line of an unread row by its state and with the night off, and a parked
// fill's questions left out of Yours to do.

import { describe, expect, it } from "vitest";
import type { PostingRow } from "../src/pages/postings/model";
import { readMatches, unarchiveAsks } from "../src/add/rules";
import {
  NOT_READ_ARCHIVED, NOT_READ_COPY, NOT_READ_EXPIRED, NOT_READ_OFF, NOT_READ_TONIGHT, unarchiveFree, unarchivedToast,
  whyOf,
} from "../src/pages/postings/model";
import { withoutParked } from "../src/pages/workspace/form";
import page from "../sample/postings.json";

const ROWS = (page as unknown as { rows: PostingRow[] }).rows;
const UNREAD = ROWS.find((r) => r.id === 1403)!;

describe("Unarchive", () => {
  it("is paid, with no free line, only when the poller's posting comes back to be read again", () => {
    expect(unarchiveFree({ added_by: "poller", state: "triaged", copy_of: null })).toBeUndefined();
    expect(unarchiveFree({ added_by: "you", state: "triaged", copy_of: null }))
      .toBe("It comes back untriaged: triage runs only when you click Triage.");
    expect(unarchiveFree({ added_by: "poller", state: "expired", copy_of: null }))
      .toBe("It stays expired, so nothing is read and nothing is spent.");
    expect(unarchiveFree({ added_by: "poller", state: "triaged", copy_of: 7 }))
      .toBe("It is a copy, so nothing is read and nothing is spent.");
  });

  it("toasts what came of it", () => {
    expect(unarchivedToast({ added_by: "poller", state: "triaged", copy_of: null })).toBe("Brought back from the archive; triage queued.");
    expect(unarchivedToast({ added_by: "poller", state: "triaged", copy_of: 7 })).toBe("Brought back from the archive; a copy is never read.");
    expect(unarchivedToast({ added_by: "you", state: "expired", copy_of: null })).toBe("Brought back from the archive; it stays expired.");
  });

  it("asks no price for a copy the Add dialog found", () => {
    const [match] = readMatches({ postings: [{ id: 5, company: "A", title: "B", state: "triaged", added_by: "poller",
                                               archived: true, copy_of: 4 }] })!;
    expect(match!.copy_of).toBe(4);
    expect(unarchiveAsks(match!)).toBe(false);
    expect(unarchiveAsks({ ...match!, copy_of: null })).toBe(true);
    expect(readMatches({ postings: [{ id: 5, added_by: "poller" }] })![0]!.copy_of).toBeNull();
  });
});

describe("the Why line of a posting no model read", () => {
  it("says what reads it only while it waits for a triage, and nothing about tonight with the night off", () => {
    expect(UNREAD.awaits_triage).toBe(true);
    expect(whyOf(UNREAD, true).text).toBe(NOT_READ_TONIGHT);
    expect(whyOf(UNREAD, false).text).toBe(NOT_READ_OFF);
    expect(NOT_READ_OFF).toBe("Not read yet. Read it now.");
  });

  it("gives an archived, expired or copied row its state's own line", () => {
    const off = { ...UNREAD, awaits_triage: false };
    expect(whyOf({ ...off, copy_of: 1401 }, true).text).toBe(NOT_READ_COPY);
    expect(whyOf({ ...off, state: "expired" }, true).text).toBe(NOT_READ_EXPIRED);
    expect(whyOf({ ...off, archived_at: "2026-12-01T10:00:00Z" }, true).text).toBe(NOT_READ_ARCHIVED);
    expect(whyOf({ ...off, archived_at: "2026-12-01T10:00:00Z" }, true).kind).toBe("unread");
  });
});

describe("Yours to do while a fill is parked", () => {
  it("leaves out each question the parked fill names, by its name or its label", () => {
    const list = [{ name: "q1", label: "Why us?" }, { name: "q2", label: "Visa" }, { label: "Pronouns" }];
    const fields = [{ name: "q1", label: "Why us, in short?" }, { name: "other", label: "Pronouns" }];
    expect(withoutParked(list, fields).map((q) => q.label)).toEqual(["Visa"]);
    expect(withoutParked(list, [])).toEqual(list);
  });
});
