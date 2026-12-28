/**
 * Funciones puras de formato: fechas relativas, explicaciones y markdown mínimo.
 */

const SHORT_DATE = new Intl.DateTimeFormat("es-ES", {
  day: "numeric",
  month: "short",
  timeZone: "Europe/Madrid",
});

export function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function normalizeName(value) {
  return String(value ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

/**
 * Línea de firma: «El País · Juan Pérez». Sin autor, o si el autor coincide con
 * el medio (sin distinguir mayúsculas ni tildes), solo el medio.
 */
export function bylineText(sourceName, author) {
  const source = String(sourceName ?? "").trim();
  const name = String(author ?? "").trim();
  if (!name || normalizeName(name) === normalizeName(source)) return source;
  return source ? `${source} · ${name}` : name;
}

export function relativeTime(iso, nowMs) {
  if (!iso) return "";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";

  const diff = Math.max(0, nowMs - then);
  const minutes = Math.floor(diff / 60_000);
  if (minutes < 1) return "ahora mismo";
  if (minutes < 60) return `hace ${minutes} min`;

  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `hace ${hours} h`;
  if (hours < 48) return "ayer";

  return SHORT_DATE.format(new Date(then));
}

/** Texto de la última actualización de la portada: «actualizado hace 12 min». */
export function updatedText(iso, nowMs) {
  const relative = relativeTime(iso, nowMs);
  return relative ? `actualizado ${relative}` : "";
}
