import { h, render, type Directive } from "vue";
import { Check, Copy } from "lucide-vue-next";

const COPIED_MS = 1600;

function showState(button: HTMLButtonElement, copied: boolean): void {
  render(h(copied ? Check : Copy, { size: 14, "aria-hidden": "true" }), button);
  button.title = copied ? "Copied" : "Copy";
  button.setAttribute("aria-label", copied ? "Copied" : "Copy code");
}

function addCopyButton(pre: HTMLPreElement): void {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "chat-code-copy";
  showState(button, false);
  let resetTimer: ReturnType<typeof setTimeout> | undefined;
  button.addEventListener("click", async () => {
    try {
      // Markdown ends a fenced block with a line break that nobody wrote.
      await navigator.clipboard.writeText((pre.textContent ?? "").replace(/\n$/, ""));
    } catch {
      return;
    }
    showState(button, true);
    clearTimeout(resetTimer);
    resetTimer = setTimeout(() => showState(button, false), COPIED_MS);
  });

  // The block scrolls sideways, so the button sits on a frame around it, not inside it.
  const frame = document.createElement("div");
  frame.className = "chat-code";
  pre.replaceWith(frame);
  frame.append(pre, button);
}

function addCopyButtons(root: HTMLElement): void {
  for (const pre of root.querySelectorAll("pre")) {
    if (!pre.parentElement?.classList.contains("chat-code")) addCopyButton(pre);
  }
}

/**
 * Puts a Copy button on every code block of a `v-html` markdown element. The buttons are added
 * after the HTML is sanitized, and again each time a streaming reply replaces that HTML.
 */
export const vCodeCopy: Directive<HTMLElement> = {
  mounted: addCopyButtons,
  updated: addCopyButtons,
};
