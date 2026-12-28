/* Resumen semanal: rango de fechas, títulos y enlaces. Lógica pura. */

function parseDay(day) {
  const value = String(day ?? "");
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return null;
  const date = new Date(`${value}T12:00:00Z`);
  if (Number.isNaN(date.getTime())) return null;
  return date;
}

function iso(date) {
  return date.toISOString().slice(0, 10);
}

function monthName(date) {
  return new Intl.DateTimeFormat("es-ES", {
    month: "long",
    timeZone: "UTC",
  }).format(date);
}

function dayMonth(date) {
  return `${date.getUTCDate()} de ${monthName(date)}`;
}

/** Primer y último día de los 7 que acaban en `day` (la ventana real son 7×24 h hasta la hora del resumen). */
export function weekRange(day) {
  const end = parseDay(day);
  if (!end) return null;
  const start = new Date(end);
  start.setUTCDate(end.getUTCDate() - 6);
  return { start: iso(start), end: iso(end) };
}

/** «Semana del 7 al 13 de diciembre» para el domingo indicado. */
export function weekRangeLabel(day) {
  const range = weekRange(day);
  if (!range) return "";
  const start = parseDay(range.start);
  const end = parseDay(range.end);
  const text =
    start.getUTCMonth() === end.getUTCMonth()
      ? `del ${start.getUTCDate()} al ${dayMonth(end)}`
      : `del ${dayMonth(start)} al ${dayMonth(end)}`;
  return `Semana ${text}`;
}

/** Título de la página: «Lo más contado de la semana del …». */
export function weekTitle(day) {
  const label = weekRangeLabel(day);
  if (!label) return "Lo más contado de la semana";
  return `Lo más contado de la ${label.toLowerCase()}`;
}

/** Ruta del resumen semanal; sin día, el último. */
export function weekHref(day = null) {
  return day ? `#/resumen/semana/${encodeURIComponent(day)}` : "#/resumen/semana";
}

/** Semanas de la más reciente a la más antigua, sin mutar la lista. */
export function weeksNewestFirst(items) {
  return (Array.isArray(items) ? [...items] : []).sort((left, right) =>
    String(right?.day ?? "").localeCompare(String(left?.day ?? "")),
  );
}
