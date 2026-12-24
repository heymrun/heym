export type Point = readonly [x: number, y: number];

/** Which way a light runs along a connection; `back` is from its end to its start. */
export type Light = "forward" | "back" | null;

/** The curve between two handles, bent like a connection on the canvas. */
export function edgePath([x1, y1]: Point, [x2, y2]: Point, vertical = false): string {
  if (vertical) {
    const bend = (y2 - y1) / 2;
    return `M${x1} ${y1} C${x1} ${y1 + bend} ${x2} ${y2 - bend} ${x2} ${y2}`;
  }
  const bend = (x2 - x1) / 2;
  return `M${x1} ${y1} C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}`;
}
