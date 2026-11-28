export const DEFAULT_TEMPERATURE = 0.7;

/**
 * Parses numeric temperature input.
 * Returns the parsed number if valid and finite, or null if the input is empty or invalid.
 */
export function parseTemperatureInput(raw: unknown): number | null {
  if (raw === "" || raw === null || raw === undefined) {
    return null;
  }
  if (typeof raw === "number") {
    return Number.isFinite(raw) && !Number.isNaN(raw) ? raw : null;
  }
  const str = String(raw).trim();
  if (str === "") {
    return null;
  }
  const parsed = parseFloat(str);
  if (!Number.isFinite(parsed) || Number.isNaN(parsed)) {
    return null;
  }
  return parsed;
}

/**
 * Handles temperature input updates.
 * Ignores empty or invalid input to preserve in-progress typing (such as typing '0.' in <input type="number">)
 * and keeps the last valid value, updating the node data only when the input is a valid number.
 */
export function handleTemperatureInput(
  raw: unknown,
  updateNodeData: (key: string, value: unknown) => void,
): void {
  const parsed = parseTemperatureInput(raw);
  if (parsed !== null) {
    updateNodeData("temperature", parsed);
  }
}
