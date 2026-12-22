/** What a pasted cookie export holds, checked before the form sends it. */
export interface CookieExport {
  /** The entries as they were pasted; Heym brings them to one spelling. */
  cookies: Record<string, unknown>[];
  usable: number;
  /** Entries without a name or a value, which are left out. */
  skipped: number;
  /** Whether a usable cookie would be sent to the website's address. */
  fitsSite: boolean;
  error: string;
}

const EMPTY: CookieExport = { cookies: [], usable: 0, skipped: 0, fitsSite: true, error: "" };

function isUsable(cookie: Record<string, unknown>): boolean {
  const { name, value } = cookie;
  if (typeof name !== "string" || !name.trim()) return false;
  return typeof value === "number" || (typeof value === "string" && value.trim() !== "");
}

function hostOf(address: string): string {
  try {
    return new URL(address.includes("://") ? address : `https://${address}`).hostname.toLowerCase();
  } catch {
    return "";
  }
}

function belongsTo(cookie: Record<string, unknown>, host: string): boolean {
  const domain = typeof cookie.domain === "string" ? cookie.domain.toLowerCase().replace(/^\./, "") : "";
  return !domain || host === domain || host.endsWith(`.${domain}`);
}

/** Read an export: an array of cookies, or a saved browser state with one in `cookies`. */
export function readCookieExport(text: string, address: string): CookieExport {
  if (!text.trim()) return EMPTY;
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { ...EMPTY, error: "This is not valid JSON. Paste the whole export, from [ to ]." };
  }
  const list = Array.isArray(parsed) ? parsed : (parsed as { cookies?: unknown } | null)?.cookies;
  if (!Array.isArray(list)) return { ...EMPTY, error: "Paste a JSON array of cookies." };
  const cookies = list.filter((item): item is Record<string, unknown> => typeof item === "object" && item !== null);
  const usable = cookies.filter(isUsable);
  if (usable.length === 0) return { ...EMPTY, error: "None of these cookies has a name and a value." };
  const host = hostOf(address.trim());
  return {
    cookies: usable,
    usable: usable.length,
    skipped: list.length - usable.length,
    fitsSite: !host || usable.some((cookie) => belongsTo(cookie, host)),
    error: "",
  };
}

/** Whether the address can be opened: a website, without a user name or password in it. */
export function isWebsiteAddress(address: string): boolean {
  const text = address.trim();
  if (!text || /\s/.test(text)) return false;
  try {
    const url = new URL(text.includes("://") ? text : `https://${text}`);
    return ["http:", "https:"].includes(url.protocol) && url.hostname !== "" && !url.username && !url.password;
  } catch {
    return false;
  }
}
