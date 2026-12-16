// Implements docs/architecture.md §6 (Proof, the new interface: Settings; docs/console/settings.md): Settings' words and
// arithmetic, on the fixture: which change raises a limit, a typed value as the JSON the route takes, a changed model's
// estimate from the price list, and today's spend by step adding up to the frame's figure to the cent.

import { describe, expect, it } from "vitest";
import settings from "../sample/settings.json";
import activity from "../sample/activity.json";
import {
  type ModelRow, type SettingRow, type SettingsRead, centsWords, isLimit, modelEstimate, nameOf, parsed, pricesOf,
  raiseQuestion, raises, savedWords, stepsToday,
} from "../src/pages/settings/model";

const read = settings as unknown as SettingsRead;
const rows = read.groups.flatMap((g) => g.rows);
const knob = (k: string) => rows.find((r) => "knob" in r && r.knob === k) as SettingRow;
const models = read.groups.find((g) => g.key === "models")!.rows as ModelRow[];

describe("Settings' words", () => {
  it("says a switch with no double negative and a limit raised as a question", () => {
    expect(nameOf(knob("poller_paused"))).toBe("Nightly poll");
    expect(savedWords(knob("poller_paused"), true)).toBe("Nightly poll is off.");
    expect(savedWords(knob("poll_triage"), true)).toBe("Triage what a poll finds is on.");
    const ceiling = knob("daily_cost_ceiling");
    expect(raises(ceiling, 500)).toBe(true);
    expect(raises(ceiling, 5)).toBe(false);
    expect(raises(ceiling, null)).toBe(true);                       // no limit at all
    expect(raiseQuestion(ceiling, 500)).toBe("Raise Most to spend in a day to $500.00?");
    expect(isLimit("token_ceiling.tailor_resume") && !isLimit("credit_amount")).toBe(true);
    expect(raises(knob("credit_amount"), 1000)).toBe(false);
  });

  it("sends what a field says as the route's JSON", () => {
    expect(parsed(knob("daily_cost_ceiling"), "12.5")).toBe(12.5);
    expect(parsed(knob("daily_cost_ceiling"), "")).toBeNull();
    expect(parsed(knob("daily_cost_ceiling"), "lots")).toBe("lots");   // the start check's words refuse it
  });

  it("estimates a call on another model from the price list", () => {
    const triage = models.find((m) => m.prompt === "triage")!;
    const said = modelEstimate(triage, pricesOf(read), "claude-sonnet-5-5");
    expect(said.figure).toBe("About $0.0072");
    expect(said.line).toContain("An estimate");
    expect(modelEstimate(models.find((m) => m.spend.calls === 0)!, pricesOf(read), "claude-sonnet-5-5").figure).toBe("");
  });

  it("adds today's spend by step up to the frame's figure, to the cent", () => {
    const steps = stepsToday(models, activity.budget.spent)!;
    expect(steps.reduce((sum, s) => sum + s.cents, 0)).toBe(Math.round(activity.budget.spent * 100));
    expect(steps.at(-1)!.key).toBe("rest");
    const over = stepsToday(models, 1)!;                            // the night's calls taken out
    expect(over.reduce((sum, s) => sum + s.cents, 0)).toBe(100);
    expect(centsWords(over.at(-1)!.cents).startsWith("-$")).toBe(true);
    expect(stepsToday(models, undefined)).toBeNull();
  });
});
