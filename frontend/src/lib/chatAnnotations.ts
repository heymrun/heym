/**
 * Passages a user marked in earlier messages, each with a note, sent with their next message.
 *
 * On send they are appended to the message as an `[HEYM ANNOTATIONS]` block, before the
 * `[HEYM CONTEXT]` block. Each line carries the passage and the note as JSON strings, so quotes
 * and line breaks survive the round trip. The UI parses the block back out and shows it as quotes.
 */

export interface ChatAnnotation {
  /** The marked passage, as the reader selected it. */
  quote: string;
  /** What the reader wrote about it; may be empty. */
  note: string;
}

export interface ExtractedChatAnnotations {
  text: string;
  annotations: ChatAnnotation[];
}

export const CHAT_ANNOTATIONS_HEADER = "[HEYM ANNOTATIONS]";
/** A longer selection is cut here: the model already has the whole message in the conversation. */
export const ANNOTATION_QUOTE_MAX_CHARS = 2000;

const JSON_STRING = String.raw`"(?:[^"\\]|\\.)*"`;
const ANNOTATION_LINE = new RegExp(`^- Quote: (${JSON_STRING}) Note: (${JSON_STRING})$`);

/** A selection as it is kept: trimmed, without runs of blank lines, at most the maximum length. */
export function annotationQuote(selection: string): string {
  const text = selection.replace(/\r\n?/g, "\n").replace(/\n{3,}/g, "\n\n").trim();
  if (text.length <= ANNOTATION_QUOTE_MAX_CHARS) return text;
  return `${text.slice(0, ANNOTATION_QUOTE_MAX_CHARS).trimEnd()}…`;
}

function formatLine(annotation: ChatAnnotation): string {
  return `- Quote: ${JSON.stringify(annotation.quote)} Note: ${JSON.stringify(annotation.note.trim())}`;
}

function parseString(raw: string): string | null {
  try {
    const value: unknown = JSON.parse(raw);
    return typeof value === "string" ? value : null;
  } catch {
    return null;
  }
}

function parseLine(line: string): ChatAnnotation | null {
  const match = ANNOTATION_LINE.exec(line);
  if (!match) return null;
  const quote = parseString(match[1]);
  const note = parseString(match[2]);
  if (quote === null || note === null || !quote) return null;
  return { quote, note };
}

/** Append the annotations to a message; returns the text unchanged when there are none. */
export function appendChatAnnotations(text: string, annotations: readonly ChatAnnotation[]): string {
  const kept = annotations.filter((annotation) => annotation.quote.trim());
  if (kept.length === 0) return text;
  const block = [CHAT_ANNOTATIONS_HEADER, ...kept.map(formatLine)].join("\n");
  const body = text.trim();
  return body ? `${body}\n\n${block}` : block;
}

/** Split a stored user message into its text and the annotations it carries. */
export function extractChatAnnotations(content: string): ExtractedChatAnnotations {
  const marker = `\n\n${CHAT_ANNOTATIONS_HEADER}\n`;
  const opening = `${CHAT_ANNOTATIONS_HEADER}\n`;
  const start = content.startsWith(opening) ? 0 : content.indexOf(marker);
  if (start === -1) return { text: content, annotations: [] };

  const from = start === 0 && content.startsWith(opening) ? opening.length : start + marker.length;
  const lines = content.slice(from).split("\n");
  const annotations: ChatAnnotation[] = [];
  for (const line of lines) {
    const annotation = parseLine(line);
    if (!annotation) break;
    annotations.push(annotation);
  }
  if (annotations.length === 0) return { text: content, annotations: [] };

  const rest = lines.slice(annotations.length).join("\n");
  const after = rest.trim() ? `\n${rest}` : "";
  return { text: `${content.slice(0, start)}${after}`, annotations };
}
