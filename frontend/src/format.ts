/** Short local time for timeline rows. Invalid input renders as a dash instead of "Invalid Date". */
export function formatTime(iso: string): string {
  const value = Date.parse(iso);
  if (!Number.isFinite(value)) return "-";
  return new Date(value).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}
