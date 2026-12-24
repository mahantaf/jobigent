// Implements docs/architecture.md §6 (Proof, the new interface: The kit, One local time; docs/console/kit.md). The one
// local time function every page uses: a stored time, ISO or SQLite's UTC "2026-11-28 09:12:00", read once and shown in
// the browser's own time zone (or `timeZone`, for a test), in US English's words for the parts each page asks. No other
// file under ui/src/ formats a time (tests/ui/test_local_time.py), so no raw timestamp reaches a page.

/** SQLite's `datetime('now')`, UTC with no zone written. */
const SQLITE = /^\d{4}-\d\d-\d\d \d\d:\d\d(:\d\d(\.\d+)?)?$/;

/** A stored time as a Date; null with none or when it can't be read. */
export function parseTime(at: string | number | Date | null | undefined): Date | null {
  if (at === null || at === undefined || at === "") return null;
  const when = at instanceof Date ? at
    : new Date(typeof at === "string" && SQLITE.test(at) ? `${at.replace(" ", "T")}Z` : at);
  return Number.isNaN(when.getTime()) ? null : when;
}

/** A time in the browser's time zone, the parts `options` asks for: { hour: "numeric", minute: "2-digit" } is
 * "9:12 AM", { month: "short", day: "numeric" } "Nov 28"; null with none or when it can't be read. */
export function localTime(at: string | number | Date | null | undefined, options: Intl.DateTimeFormatOptions,
                          timeZone?: string): string | null {
  const when = parseTime(at);
  if (when === null) return null;
  return when.toLocaleString("en-US", timeZone === undefined ? options : { ...options, timeZone });
}

/** A day the API names with no time, "2026-11-23", as a label: "Nov 23"; the day as given when it can't be read. A
 * calendar day, so read in UTC, never moved by the browser's zone. */
export function calendarDay(day: string, options: Intl.DateTimeFormatOptions = { month: "short", day: "numeric" }): string {
  return localTime(`${day}T00:00:00Z`, options, "UTC") ?? day;
}

/** A stamp's day in the browser's time zone, as a date field holds it: "2026-11-03"; "" when it can't be read. */
export function localDate(at: string | number | Date | null | undefined, timeZone?: string): string {
  const year = localTime(at, { year: "numeric" }, timeZone);
  if (year === null) return "";
  return `${year}-${localTime(at, { month: "2-digit" }, timeZone)}-${localTime(at, { day: "2-digit" }, timeZone)}`;
}

// --------------------------------------------------------------- a day in the browser's own zone, put together by hand,
// since an Intl formatter made on each call costs a slow machine tens of milliseconds a page

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                "November", "December"];

/** A day in full words: "Tuesday, November 24", the date over Tonight's headline. */
export function dateWords(now: Date): string {
  return `${DAYS[now.getDay()]}, ${MONTHS[now.getMonth()]} ${now.getDate()}`;
}

/** Today as the sent route takes it: "2026-11-24". */
export function today(now: Date = new Date()): string {
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

/** How many calendar days `when` is before `now`: 0 the same day, 1 yesterday, less than 0 a later day. */
export function daysAgo(when: Date, now: Date): number {
  const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  return Math.round((day(now) - day(when)) / 86_400_000);
}
