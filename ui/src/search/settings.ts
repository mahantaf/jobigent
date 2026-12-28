// Implements docs/architecture.md §6 (Proof, the new interface: Search and jump; docs/console/add.md). Every setting GET
// /api/settings lists, as Search's items (issue 1896), each by the name Settings gives it, found by its line and its
// file key too, with its value on the right, opening Settings at it (arrive.ts). Loaded when Search first opens: it
// needs Settings' names, which the frame doesn't load.

import {
  CELL_NAMES, MODEL_CELLS, NIGHT_KNOB, type SettingRow, type SettingsRead, choiceWords, lineOf, nameOf, valueWords,
} from "../pages/settings/model";
import { AT_PARAM } from "./arrive";
import type { Item } from "./results";

function noteOf(row: SettingRow, value: unknown): string | undefined {
  if (value !== null && typeof value === "object") return undefined;      // a list or a map is too long for a note
  if (row.kind === "bool") return row.knob === "poller_paused" ? (value === true ? "off" : "on") : valueWords(row.knob, value);
  return row.choices ? choiceWords(row.knob, value) : valueWords(row.knob, value);
}

function itemOf(row: SettingRow, label: string, value: unknown = row.value): Item {
  const note = noteOf(row, value);
  return { group: "Settings and money", label, words: [lineOf(row), row.plain ?? "", row.knob.replaceAll(/[._]/g, " ")].join(" "),
           ...(note === undefined ? {} : { note }), run: { go: `/settings?${AT_PARAM}=${encodeURIComponent(row.knob)}` } };
}

/** Every setting of the read, in Settings' order; the night's budget is the Nightly switch's, as Settings shows it. */
export function fromSettings(read: SettingsRead): Item[] {
  return read.groups.flatMap((group) => group.rows.flatMap((row): Item[] => "knob" in row
    ? [itemOf(row, nameOf(row), row.knob === NIGHT_KNOB ? read.nightly.budget : row.value)]
    : MODEL_CELLS.map((cell) => itemOf(row[cell], `${CELL_NAMES[cell]}, ${row.prompt}`))));
}
