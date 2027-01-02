// Implements docs/architecture.md §6 (Proof, the new interface: The kit; docs/console/kit.md). Copying a text the user asked for:
// the Form tab's answers and an opened notification's technical detail.

/** The text on the clipboard: the Clipboard API where the page is a secure context, else a selected box and the
 * browser's copy command, which is all a page served over plain http on the tailnet has. */
export async function copied(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // refused: the copy command below may still be allowed
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  const back = document.activeElement as HTMLElement | null;
  document.body.append(area);
  area.select();
  let done = false;
  try {
    done = document.execCommand("copy");
  } catch {
    done = false;
  }
  area.remove();
  back?.focus();
  return done;
}
