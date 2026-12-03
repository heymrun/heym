export interface CsvPreview {
  headers: string[];
  rows: string[][];
}

const DEFAULT_MAX_PREVIEW_ROWS = 5;

/**
 * Parses CSV headers and up to `maxRows` data records for preview.
 * Keeps quoted commas, escaped quotes (`""`), and line breaks inside quoted fields in one cell,
 * handles LF, CRLF, and bare CR record terminators, and stops early after `maxRows` data rows.
 */
export function parseCsvPreview(
  text: string,
  maxRows: number = DEFAULT_MAX_PREVIEW_ROWS,
): CsvPreview {
  const input = text.startsWith("\uFEFF") ? text.slice(1) : text;
  if (input.length === 0) {
    return { headers: [], rows: [] };
  }

  let headers: string[] | null = null;
  const rows: string[][] = [];

  let row: string[] = [];
  let field = "";
  let inQuotes = false;
  let fieldQuoted = false;
  let atFieldStart = true;

  const commitRecord = (): boolean => {
    row.push(field);
    field = "";
    const isBlankLine = row.length === 1 && !fieldQuoted && row[0].trim() === "";
    fieldQuoted = false;
    atFieldStart = true;

    if (!isBlankLine) {
      if (headers === null) {
        headers = row.map((h) => h.trim());
        if (maxRows <= 0) {
          row = [];
          return true;
        }
      } else {
        rows.push(row);
        if (rows.length >= maxRows) {
          row = [];
          return true;
        }
      }
    }

    row = [];
    return false;
  };

  for (let i = 0; i < input.length; i++) {
    const ch = input[i];

    if (inQuotes) {
      if (ch === '"') {
        if (input[i + 1] === '"') {
          field += '"';
          i++;
        } else {
          inQuotes = false;
        }
      } else {
        field += ch;
      }
      continue;
    }

    if (atFieldStart && ch === '"') {
      inQuotes = true;
      fieldQuoted = true;
      atFieldStart = false;
      continue;
    }

    if (ch === ",") {
      row.push(field);
      field = "";
      fieldQuoted = false;
      atFieldStart = true;
      continue;
    }

    if (ch === "\r" || ch === "\n") {
      if (ch === "\r" && input[i + 1] === "\n") {
        i++;
      }
      if (commitRecord()) {
        return { headers: headers ?? [], rows };
      }
      continue;
    }

    field += ch;
    atFieldStart = false;
  }

  if (field.length > 0 || row.length > 0 || fieldQuoted) {
    commitRecord();
  }

  return { headers: headers ?? [], rows };
}
