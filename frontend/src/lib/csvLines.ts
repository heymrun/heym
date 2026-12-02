/** Splits CSV text on CRLF, bare CR and LF, like the backend readers, dropping blank lines. */
export function splitCsvLines(text: string): string[] {
  return text.split(/\r\n|\r|\n/).filter((line) => line.trim());
}
