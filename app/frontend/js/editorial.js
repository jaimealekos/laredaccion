/* Editorial: lista paginada de editoriales identificados en los medios. */

import { escapeHtml as esc } from "./format.js";

const MADRID = "Europe/Madrid";
const DAY_KEY = new Intl.DateTimeFormat("en-CA", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  timeZone: MADRID,
});
const WEEKDAY = new Intl.DateTimeFormat("es-ES", { weekday: "long", timeZone: MADRID });
const MONTH = new Intl.DateTimeFormat("es-ES", { month: "long", timeZone: MADRID });
const MONTH_YEAR = new Intl.DateTimeFormat("es-ES", {
  month: "long",
  year: "numeric",
  timeZone: MADRID,
});

function count(value) {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

/** Día de Madrid (AAAA-MM-DD) de la pieza: su `date` o, si falta, `first_seen`. */
function dayKey(item) {
  const dateValue = String(item?.date ?? "").trim();
  const raw = dateValue || String(item?.first_seen ?? "").trim();
  const date = new Date(raw);
  return raw && !Number.isNaN(date.getTime()) ? DAY_KEY.format(date) : "";
}

/** Días naturales entre dos claves AAAA-MM-DD. */
function daysBetween(from, to) {
  return Math.round((Date.parse(to) - Date.parse(from)) / 86400000);
}

/** Una pieza: medio y titular enlazado. La fecha la da su día. */
export function editorialItemHtml(item) {
  return `<article class="editorial-item">
    <p class="editorial-paper">${esc(item?.source_name ?? "")}</p>
    <h3 class="editorial-title"><a class="editorial-link" href="${esc(item?.url ?? "")}" target="_blank" rel="noopener noreferrer">${esc(item?.title ?? "")}</a></h3>
  </article>`;
}

/** Concatenación escapada de las piezas; vacía si no hay. */
export function editorialItemsHtml(items = []) {
  const list = Array.isArray(items) ? items : [];
  return list.map((item) => editorialItemHtml(item)).join("");
}

/** Piezas agrupadas por día, en el orden en que llegan. */
export function editorialDays(items = []) {
  const days = new Map();
  for (const item of Array.isArray(items) ? items : []) {
    const key = dayKey(item);
    if (!days.has(key)) days.set(key, []);
    days.get(key).push(item);
  }
  return [...days].map(([key, dayItems]) => ({ key, items: dayItems }));
}

/** Marca del día: número grande, «Hoy» o «Ayer», día de la semana y mes. */
export function editorialDayHeadHtml(key, now = new Date()) {
  if (!key) {
    return '<h2 class="editorial-day-head"><span class="editorial-day-week">Sin fecha</span></h2>';
  }
  // Mediodía UTC: cae en el mismo día en Madrid, sea verano o invierno.
  const date = new Date(`${key}T12:00:00Z`);
  const today = DAY_KEY.format(now);
  const ago = daysBetween(key, today);
  const relative = ago === 0 ? "Hoy" : ago === 1 ? "Ayer" : "";
  const month = key.slice(0, 4) === today.slice(0, 4) ? MONTH : MONTH_YEAR;
  return `<h2 class="editorial-day-head"><time class="editorial-day-time" datetime="${key}">
      <span class="editorial-day-num">${Number(key.slice(8))}</span>
      <span class="editorial-day-text">
        ${relative ? `<span class="editorial-day-rel">${relative}</span>` : ""}
        <span class="editorial-day-week">${esc(WEEKDAY.format(date))}</span>
        <span class="editorial-day-month">${esc(month.format(date))}</span>
      </span>
    </time></h2>`;
}

/** Bloque de un día con su marca y sus piezas. */
export function editorialDayHtml(day, now = new Date()) {
  const key = day?.key ?? "";
  return `<section class="editorial-day" data-editorial-day="${esc(key)}">
    ${editorialDayHeadHtml(key, now)}
    <div class="editorial-day-list" data-editorial-day-list>${editorialItemsHtml(day?.items)}</div>
  </section>`;
}

/** Botón «Cargar más» solo si todavía quedan editoriales por mostrar. */
export function editorialMoreHtml(total, shown) {
  if (count(total) > count(shown)) {
    return '<button type="button" class="btn btn-secondary editorial-more" data-editorial-more>Cargar más</button>';
  }
  return "";
}

/** Página completa de Editorial, por días, con el botón de paginación. */
export function editorialHtml(data = {}, now = new Date()) {
  const items = Array.isArray(data?.items) ? data.items : [];
  if (!items.length) {
    return `<div class="editorial-page">
      <header class="editorial-head"><h1>Editorial</h1></header>
      <div class="empty"><p>Todavía no hay editoriales.</p></div>
    </div>`;
  }
  return `<div class="editorial-page">
    <header class="editorial-head"><h1>Editorial</h1></header>
    <div class="editorial-list" data-editorial-list>${editorialDays(items).map((day) => editorialDayHtml(day, now)).join("")}</div>
    <div class="editorial-more-row" data-editorial-more-row>${editorialMoreHtml(data?.total, items.length)}</div>
  </div>`;
}
