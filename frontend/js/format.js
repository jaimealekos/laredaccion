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

const COVERAGE_LABEL = /^en \d+ portadas?$/;

/** ¿Es la etiqueta de cobertura del «Por qué» («en 8 portadas»)? */
export function isCoverageLabel(label) {
  return COVERAGE_LABEL.test(String(label ?? ""));
}

/** Un titular por periódico de la historia, el principal primero: [{source, title}]. */
export function coverageHeadlines(story) {
  const lead = story?.lead;
  const articles = [lead, ...(Array.isArray(story?.articles) ? story.articles : [])];
  const seen = new Set();
  const lines = [];
  for (const article of articles) {
    if (!article?.title) continue;
    const key = article.source_id ?? article.source_name;
    if (seen.has(key)) continue;
    seen.add(key);
    lines.push({ source: String(article.source_name ?? ""), title: String(article.title) });
  }
  return lines;
}

export function explanationText(explanation) {
  if (!Array.isArray(explanation) || explanation.length === 0) return "";
  return explanation.map((item) => item.label).join(" · ");
}
