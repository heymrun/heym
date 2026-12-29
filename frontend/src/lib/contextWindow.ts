/** Fewer tokens than any chat model takes: `128` is almost always meant as 128K. */
export const MIN_CONTEXT_WINDOW = 1_000;
const MAX_CONTEXT_WINDOW = 100_000_000;

export const CONTEXT_WINDOW_HINT = "Enter the context as 200000, 200K or 1M.";

/** `1050000` as `1.05M`, `202752` as `203K`. */
export function formatContextWindow(tokens: number | null | undefined): string {
  if (!tokens) return "—";
  if (tokens >= 999_500) return `${parseFloat((tokens / 1_000_000).toFixed(2))}M`;
  return tokens >= 1_000 ? `${Math.round(tokens / 1_000)}K` : String(tokens);
}

/** Tokens from `200000`, `200,000`, `200.000`, `200K` or `1.05M`; null when it is not a usable size. */
export function parseContextWindow(text: string): number | null {
  const value = text.replace(/[\s_]/g, "").toUpperCase();
  const short = /^(\d+(?:[.,]\d+)?)([KM])$/.exec(value);
  let tokens: number;
  if (short) {
    const unit = short[2] === "M" ? 1_000_000 : 1_000;
    tokens = Math.round(parseFloat(short[1].replace(",", ".")) * unit);
  } else if (/^\d+$/.test(value) || /^\d{1,3}(?:([.,])\d{3})(?:\1\d{3})*$/.test(value)) {
    tokens = Number(value.replace(/[.,]/g, ""));
  } else {
    return null;
  }
  return tokens >= MIN_CONTEXT_WINDOW && tokens <= MAX_CONTEXT_WINDOW ? tokens : null;
}
