const INPUT =
  "w-full border border-border bg-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50";

/** The look of a field somebody answers in, in the two sizes of `ReviewButton`. */
export function reviewInputClass(roomy = false): string {
  const size = roomy
    ? "rounded-xl px-4 py-2.5 text-base sm:text-sm"
    : "rounded-md px-2.5 py-1.5 text-base sm:text-xs";
  return `${INPUT} ${size}`;
}
