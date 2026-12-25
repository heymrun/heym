/** The base address of a website: `linkedin.com` for `https://www.linkedin.com/login`. */
export function baseSite(address: string): string {
  const text = address.trim();
  if (!text) return "";
  try {
    const host = new URL(text.includes("://") ? text : `https://${text}`).hostname.toLowerCase();
    return host.split(".").length > 2 ? host.replace(/^www\./, "") : host;
  } catch {
    return "";
  }
}
