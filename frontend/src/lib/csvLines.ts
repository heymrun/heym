/**
 * Splits CSV text into lines, dropping blank ones. A bare CR is a line break only
 * when the text has no LF at all, so a CR inside a quoted cell of an LF file is kept.
 */
export function splitCsvLines(text: string): string[] {
  const separator = text.includes("\n") ? /\r?\n/ : /\r/;
  return text.split(separator).filter((line) => line.trim());
}
