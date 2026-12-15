/** Fast, collision-free UUID generation across environments. */
export function generateUUID(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

/** Formats a UTC Vault timestamp string into the user's local display time. */
export function formatDate(dateStr?: string): string {
  if (!dateStr) return "Just now";
  try {
    const trimmed = dateStr.trim();
    let isoStr = trimmed.includes("T") ? trimmed : trimmed.replace(" ", "T");
    // Vault stores UTC timestamps in SQLite without explicit offsets
    if (!isoStr.endsWith("Z") && !isoStr.includes("+") && !/-\d{2}:\d{2}$/.test(isoStr)) {
      isoStr += "Z";
    }
    const date = new Date(isoStr);
    if (isNaN(date.getTime())) return dateStr;

    const now = new Date();
    const isToday =
      date.getDate() === now.getDate() &&
      date.getMonth() === now.getMonth() &&
      date.getFullYear() === now.getFullYear();

    const timePart = date.toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
    });

    if (isToday) {
      return `Today at ${timePart}`;
    }

    return (
      date.toLocaleDateString([], {
        month: "short",
        day: "numeric",
        year: date.getFullYear() !== now.getFullYear() ? "numeric" : undefined,
      }) + ` • ${timePart}`
    );
  } catch {
    return dateStr;
  }
}
