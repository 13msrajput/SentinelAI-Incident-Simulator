import type { KeyboardEvent, MouseEvent } from "react";

// showModal makes the rest of the document inert, but sequential navigation
// at either edge can still leave the document for browser chrome.
function keepDialogFocus(event: KeyboardEvent<HTMLDialogElement>) {
  if (
    event.key !== "Tab" ||
    event.defaultPrevented ||
    event.altKey ||
    event.ctrlKey ||
    event.metaKey
  )
    return;

  // Results, actions and their enabled state can change while the dialog is open.
  const controls = Array.from(
    event.currentTarget.querySelectorAll<HTMLElement>(
      "a[href], button, input, select, textarea, summary, [tabindex]",
    ),
  ).filter(
    (el) =>
      el.tabIndex >= 0 &&
      !el.matches(":disabled") &&
      el.getClientRects().length > 0 &&
      getComputedStyle(el).visibility === "visible",
  );
  const first = controls[0];
  const last = controls.at(-1);
  if (
    document.activeElement === (event.shiftKey ? first : last) ||
    !controls.some((el) => el === document.activeElement)
  ) {
    event.preventDefault();
    (event.shiftKey ? last : first)?.focus();
  }
}

export const dialogFocus = {
  onKeyDown: keepDialogFocus,
  onMouseDown(event: MouseEvent<HTMLDialogElement>) {
    // Native backdrops retarget clicks to the dialog. Keep the focused field.
    if (event.target === event.currentTarget) event.preventDefault();
  },
};
