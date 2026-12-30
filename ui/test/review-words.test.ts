// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md, A review's verdict in a
// line), issue 2348: a review stored as `park` says "hold" wherever a line draws its verdict, on Tonight, in Postings
// and the drawer, in the workspace's History and in Activity's job log; send and revise keep their words, and a triage's
// verdict in the job log is untouched.

import { describe, expect, it } from "vitest";
import { verdictWord } from "../src/kit/verdict";
import { type RecentJob, finished } from "../src/pages/activity/model";
import { pageReviewWords } from "../src/pages/postings/links";
import { type Row, reviewWords } from "../src/pages/tonight/model";
import { type ShownPass, passReview } from "../src/pages/workspace/model";
import activity from "../sample/activity.json";
import tonight from "../sample/tonight.json";

const ROW = (tonight as unknown as { ready: Row[] }).ready[0]!;
const JOB = (activity as unknown as { recent: RecentJob[] }).recent[0]!;   // a finished review

describe("a review's verdict in a line (issue 2348)", () => {
  it("is send, revise or hold, and any other value as it is", () => {
    expect(["send", "revise", "park", "apply", "not_send"].map(verdictWord)).toEqual(["send", "revise", "hold", "apply", "not send"]);
  });

  it("says hold on a Tonight row", () => {
    expect(reviewWords({ ...ROW, review_score: 58, review_verdict: "park", review_projected: null, review_borderline: true }))
      .toEqual({ score: "58.0", after: ["hold", "borderline"] });
  });

  it("says hold on a Postings row and in the drawer", () => {
    expect(pageReviewWords(58, "park")).toBe("page 58.0, hold");
  });

  it("says hold on a pass of the workspace's History", () => {
    const pass = { review: { score: 58, verdict: "park" } } as unknown as ShownPass;
    expect(passReview(pass)).toBe("Review: 58.0, hold.");
  });

  it("says hold in the job log, and a triage's verdict as it is", () => {
    expect(finished({ ...JOB, verdict: "park" }, "UTC").what).toBe("Review done (hold)");
    expect(finished({ ...JOB, verdict: "skip" }, "UTC").what).toBe("Review done (skip)");
  });
});
