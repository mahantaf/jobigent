// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). Kit one, the plan's F2,
// and kit two, its F3: what every page builds from, so no page draws its own button, tab, table, dialog, drawer, menu
// or toast, and no page sends a paid request but through the Ask; and its F4, progress and loading (issue 464), so no
// page draws its own bar, grey rows or segments.

export { Button, KINDS, Spinner, type ButtonProps, type Kind } from "./Button";
export { Chip, Chips, drawsCount, type ChipProps } from "./Chip";
export { Field, type FieldProps } from "./Field";
export { Fold, type FoldProps } from "./Fold";
export { FIT_HIGH, FIT_LOW, Fit, Pill, TONES, Tag, type Tone } from "./Marks";
export { Segmented, Tabs, type SegItem, type SegmentedProps, type TabsProps } from "./Segmented";
export { Switch, type SwitchProps } from "./Switch";
export { Pager, type PagerProps } from "./Pager";
export { OWN_CLICK, followTitle, rowClickOpens } from "./rowClick";
export { EdgeBar, Table, type Column, type Row, type TableProps } from "./Table";
export {
  Bar, Job, Segments, fillProgress, nightProgress, pileProgress, tailorProgress, unknownProgress, type Amount, type BarProps,
  type JobProps, type Progress, type SegmentsProps,
} from "./Progress";
export { STAGES, Track, type TrackProps } from "./Track";
export { Ask, Estimate, useHalfPrice, type AskProps, type EstimateProps } from "./Ask";
export { AskHost, openAsk, type AskSpec } from "./AskHost";
export { BatchWait, BatchWaitLine, RowBatchWait, agoWords, batchWords, readAgainMs } from "./BatchWait";
export { TailorSelected } from "./TailorSelected";
export { DIALOG_OUT_MS, Dialog, type DialogProps } from "./Dialog";
export { DRAWER_OUT_MS, Drawer, type DrawerProps } from "./Drawer";
export { focusables, layers, returnFocus } from "./layers";
export { MENU_OUT_MS, Menu, type MenuEntry, type MenuItem, type MenuProps } from "./Menu";
export {
  FEW, durationWords, freeQuote, quoteOf, todayWords, withQuote, type PaidAction, type PaidKind, type Quote,
} from "./paid";
export {
  NOTE_WORDS, NoteMark, PostingNotes, firstLine, noteMarkLabel, writtenOn, type BoxNote, type PostingNotesProps,
} from "./Notes";
export { NOT_ADDED, useUnsent, type Unsent } from "./unsent";
export { LIFE, Toaster, clearToasts, currentToast, lifeOf, toast, type ToastSpec } from "./Toast";
