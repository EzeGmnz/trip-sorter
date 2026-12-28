export const ARROWS = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"];

/**
 * The tile an arrow key leads to. Each day starts a new row, so moving up or down keeps the column
 * and stops at the last tile of a shorter row. `days` holds how many tiles each day has.
 */
export function neighbor(days: number[], index: number, key: string, columns: number): number {
  const total = days.reduce((a, b) => a + b, 0);
  if (key === "ArrowLeft") return Math.max(0, index - 1);
  if (key === "ArrowRight") return Math.min(total - 1, index + 1);
  let start = 0;
  let day = 0;
  while (index >= start + days[day]) start += days[day++];
  const place = index - start;
  const column = place % columns;
  if (key === "ArrowUp") {
    if (place >= columns) return index - columns;
    if (day === 0) return index;
    const above = days[day - 1];
    const lastRow = Math.floor((above - 1) / columns) * columns;
    return start - above + Math.min(above - 1, lastRow + column);
  }
  if (Math.floor(place / columns) < Math.floor((days[day] - 1) / columns)) return start + Math.min(days[day] - 1, place + columns);
  if (day === days.length - 1) return index;
  return start + days[day] + Math.min(days[day + 1] - 1, column);
}
