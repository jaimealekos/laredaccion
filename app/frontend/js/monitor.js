/**
 * Lógica pura del Monitor de estado: niveles, duraciones, franjas de 24 h,
 * gráficas por hora y plegado de los medios correctos. Sin DOM.
 */

import { chartScale } from "./chart.js";
import { escapeHtml as esc, updatedText } from "./format.js";
import { proxyCellClass } from "./proxy.js";

export const LEVEL_TEXT = {
  ok: "Bien",
  warn: "Aviso",
  error: "Fallo",
  off: "Apagado",
};

/** Texto para lectores de pantalla del nivel de una luz. */
export function levelText(level) {
  return LEVEL_TEXT[level] ?? "Desconocido";
}

/** Duración legible: «12 s», «2 min 5 s», «1 h 3 min». */
export function durationText(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  if (total < 60) return `${total} s`;
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  if (minutes < 60) return rest ? `${minutes} min ${rest} s` : `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const remaining = minutes % 60;
  return remaining ? `${hours} h ${remaining} min` : `${hours} h`;
}

function integerText(value) {
  return new Intl.NumberFormat("es-ES", { maximumFractionDigits: 0 }).format(
    Number(value) || 0,
  );
}

/**
 * Cifra grande de «Última recogida» y su meta: «hace 3 min» y
 * «duró 9 s · cada 10 min». Sin última recogida devuelve un guion.
 */
export function lastCycleText(kpis, nowMs = Date.now()) {
  const iso = kpis?.last_cycle_at;
  const then = iso ? new Date(iso).getTime() : Number.NaN;
  if (!iso || Number.isNaN(then)) return { value: "—", meta: "" };

  const minutes = Math.floor(Math.max(0, nowMs - then) / 60_000);
  let value;
  if (minutes < 1) value = "ahora";
  else if (minutes < 60) value = `hace ${minutes} min`;
  else {
    const hours = Math.floor(minutes / 60);
    value = hours < 24 ? `hace ${hours} h` : `hace ${Math.floor(hours / 24)} d`;
  }

  const meta = [];
  if (kpis.last_cycle_duration_s !== null && kpis.last_cycle_duration_s !== undefined) {
    meta.push(`duró ${durationText(kpis.last_cycle_duration_s)}`);
  }
  if (kpis.cadence_min !== null && kpis.cadence_min !== undefined) {
    meta.push(`cada ${integerText(kpis.cadence_min)} min`);
  }
  return { value, meta: meta.join(" · ") };
}

/** Porcentaje con guion cuando no hay dato. */
export function percentText(value) {
  if (value === null || value === undefined) return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return `${integerText(number)} %`;
}

/** Tamaño en MB con guion cuando no hay dato. */
export function sizeText(value) {
  if (value === null || value === undefined) return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return `${new Intl.NumberFormat("es-ES", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  }).format(number)} MB`;
}

/** Texto de «actualizado hace X», con aviso de desconexión si la recarga falló. */
export function monitorUpdatedMarkup(iso, nowMs, offline = false) {
  const text = updatedText(iso, nowMs);
  const offlineTag = offline
    ? ' <span class="monitor-offline">sin conexión</span>'
    : "";
  return `${esc(text)}${offlineTag}`;
}

/** Estado de un intento de la franja: correcto, correcto sin titulares o fallido. */
export function timelineStatus(attempt) {
  if (!attempt || attempt.ok === false) return "error";
  return (Number(attempt.items) || 0) > 0 ? "ok" : "warn";
}

/** Resumen accesible de una franja: «144 intentos, 2 fallidos». */
export function timelineSummary(timeline) {
  const list = Array.isArray(timeline) ? timeline : [];
  const failed = list.filter((attempt) => attempt && attempt.ok === false).length;
  const attemptsText = list.length === 1 ? "1 intento" : `${list.length} intentos`;
  const failedText = failed === 1 ? "1 fallido" : `${failed} fallidos`;
  return { attempts: list.length, failed, label: `${attemptsText}, ${failedText}` };
}

const HOUR = new Intl.DateTimeFormat("es-ES", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

const HOUR_NUMBER = new Intl.DateTimeFormat("es-ES", {
  hour: "2-digit",
  hourCycle: "h23",
});

const HOUR_FULL = new Intl.DateTimeFormat("es-ES", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

function validDate(iso) {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** Hora del día (0-23) de un instante ISO, en hora local del navegador. */
export function hourOfDay(iso) {
  const date = validDate(iso);
  if (!date) return null;
  return Number(HOUR_NUMBER.format(date));
}

/** Hora corta de un instante ISO: «14:00». */
export function hourText(iso) {
  const date = validDate(iso);
  return date ? HOUR.format(date) : "";
}

/** Hora y fecha para el aviso: «5 dic, 14:00». */
export function hourTipText(iso) {
  const date = validDate(iso);
  return date ? HOUR_FULL.format(date) : "";
}

/** Texto del aviso instantáneo de un intento de la franja. */
export function attemptTip(attempt) {
  if (!attempt) return "";
  const when = hourTipText(attempt.ts);
  const proxy = attempt.proxy === true ? "por proxy" : "";
  if (attempt.ok === false) {
    return [when, "fallo", attempt.error, proxy].filter(Boolean).join(" · ");
  }
  const items = Number(attempt.items) || 0;
  if (items === 0) {
    return [when, "correcto sin titulares", proxy].filter(Boolean).join(" · ");
  }
  const count = items === 1 ? "1 titular" : `${items} titulares`;
  return [when, "correcto", count, proxy].filter(Boolean).join(" · ");
}

/** HTML de la franja de intentos (24 h) de un medio. */
export function renderTimeline(timeline) {
  const list = Array.isArray(timeline) ? timeline : [];
  const summary = timelineSummary(list);
  const cells = list
    .map((attempt) => {
      const status = timelineStatus(attempt);
      return `<span class="monitor-cell is-${status}${proxyCellClass(attempt)} chart-bar" data-tip="${esc(
        attemptTip(attempt),
      )}"></span>`;
    })
    .join("");
  return `<span class="monitor-timeline" role="img" aria-label="${esc(summary.label)}">${cells}</span>`;
}

/** ¿Se despliegan por defecto los medios en verde? (25 o menos). */
export function showCorrectByDefault(sources) {
  const list = Array.isArray(sources) ? sources : [];
  const correct = list.filter((source) => source && source.level === "ok").length;
  return correct <= 25;
}

/** Medios que hay que pintar según el plegado, en el orden del servidor. */
export function visibleSources(sources, showCorrect) {
  const list = Array.isArray(sources) ? sources : [];
  if (showCorrect) return list.slice();
  return list.filter((source) => source && source.level !== "ok");
}

/** Texto del botón que pliega o despliega los medios correctos. */
export function correctToggleText(count, showCorrect) {
  return `${showCorrect ? "Ocultar" : "Mostrar"} los ${count} correctos`;
}

const CHART = { width: 720, height: 180, top: 22, right: 8, bottom: 26, left: 56 };

/**
 * SVG de 24 barras por hora. `key` elige la cifra del informe; `formatValue`
 * la formatea; `extraTip` añade datos al aviso (fallos, llamadas…). Las horas
 * con `fetch_failures > 0` llevan una marca roja bajo la barra. Si todas las
 * barras son cero, devuelve `emptyText` en vez de un gráfico vacío.
 */
export function renderHourlyBars(
  hourly,
  { key, formatValue, extraTip = null, ariaLabel = "", emptyText = "" } = {},
) {
  const list = Array.isArray(hourly) ? hourly : [];
  const values = list.map((hour) => Math.max(0, Number(hour?.[key]) || 0));
  const max = Number(chartScale(values).max) || 0;
  if (max === 0) {
    return `<p class="monitor-chart-empty">${esc(emptyText || "Sin datos en 24 h")}</p>`;
  }
  const { width, height, top, right, bottom, left } = CHART;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const baseline = top + plotHeight;
  const slot = plotWidth / Math.max(list.length, 1);
  const barWidth = Math.max(2, Math.min(slot * 0.7, 24));
  const format = typeof formatValue === "function" ? formatValue : (value) => String(value);

  const bars = list
    .map((hour, index) => {
      const value = values[index];
      const x = left + slot * index + (slot - barWidth) / 2;
      const barTop = max > 0 ? baseline - (value / max) * plotHeight : baseline;
      const barHeight = Math.max(0, baseline - barTop);
      const failures = Number(hour?.fetch_failures) || 0;
      const mark =
        failures > 0
          ? `<rect x="${x}" y="${baseline + 1}" width="${barWidth}" height="3" fill="var(--c-light-error)"/>`
          : "";
      const hourNumber = hourOfDay(hour?.hour);
      const tick = [0, 6, 12, 18].includes(hourNumber)
        ? `<text x="${x + barWidth / 2}" y="${height - 8}" text-anchor="middle" font-size="11" fill="var(--c-text-2)">${hourNumber}</text>`
        : "";
      const hit = `<rect class="chart-hit" x="${left + slot * index}" y="${top}" width="${slot}" height="${plotHeight}" fill="transparent"/>`;
      const extra = typeof extraTip === "function" ? extraTip(hour) : "";
      const tip = `${hourTipText(hour?.hour)} · ${format(value)}${extra}`;
      return `<g class="chart-bar" data-tip="${esc(tip)}">
        <rect x="${x}" y="${barTop}" width="${barWidth}" height="${barHeight}" fill="var(--c-text-2)"/>
        ${mark}${tick}${hit}</g>`;
    })
    .join("");

  const maxLabel = `<text x="${left + 4}" y="${top + 12}" text-anchor="start" font-size="11" fill="var(--c-text-2)">${esc(format(max))}</text>`;
  const axis = `<line x1="${left}" y1="${baseline}" x2="${width - right}" y2="${baseline}" stroke="var(--c-border)" stroke-width="1"/>`;
  return `<svg class="monitor-chart-svg" viewBox="0 0 ${width} ${height}" width="100%" height="${height}" role="img" aria-label="${esc(ariaLabel)}">${maxLabel}${axis}${bars}</svg>`;
}

/** Nombre en castellano de cada tipo de llamada de IA. */
export const AI_KIND_LABELS = {
  tag: "Etiquetado",
  embed: "Vectores de artículos",
  cluster: "Agrupado",
  merge: "Fusión de duplicados",
  titulares: "Titulares generados",
  relevancia: "Importancia de las noticias",
  hechos: "Lo que casi nadie cuenta",
  view: "Vistas (histórico)",
  view_match: "Vistas: emparejamiento",
  view_embed: "Vistas: creación",
  profile: "Perfil de interés",
  digest: "Resumen diario",
  redaccion: "Redacción propia",
  redaccion_verificacion: "Verificación de redacción",
  giro: "Giro de la noticia",
  movimiento: "Movimiento de las noticias",
};

export function aiKindLabel(kind) {
  return AI_KIND_LABELS[kind] ?? String(kind ?? "");
}
