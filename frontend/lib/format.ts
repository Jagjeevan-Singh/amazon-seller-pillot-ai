export function money(value: number | string | null, compact = false) {
  if (value === null) return "—";
  const digits = compact ? 1 : 2;
  const amount = Number(value);
  return new Intl.NumberFormat("en-IN", {
    style: "currency", currency: "INR", notation: compact ? "compact" : "standard",
    maximumFractionDigits: digits, minimumFractionDigits: !compact && !Number.isInteger(amount) ? 2 : 0,
  }).format(amount);
}

export function count(value: number | null, compact = false) {
  if (value === null) return "—";
  return new Intl.NumberFormat("en-IN", { notation: compact ? "compact" : "standard", maximumFractionDigits: 1 }).format(value);
}

export function shortDate(day: string) {
  return new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: "UTC" })
    .format(new Date(day + "T00:00:00Z"));
}

export function istToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
}

export function istTime(value: string) {
  return new Intl.DateTimeFormat("en-IN", {
    day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata",
  }).format(new Date(value)) + " IST";
}

export function ratioText(value: string | null, suffix: string) {
  return value === null ? "—" : value + suffix;
}
