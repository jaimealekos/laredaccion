/**
 * Escalas puras y gráficas de barras en SVG. Sin dependencias ni DOM.
 * Los colores salen de las variables CSS (--c-accent, --c-border).
 */

import { escapeHtml } from "./format.js";

export const CHART_HEIGHT = 180;

const VIEW_WIDTH = 720;
const PAD = { top: 12, right: 8, bottom: 28, left: 64 };

function niceStep(rough) {
  if (!(rough > 0)) return 0;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const normalized = rough / magnitude;
  const factor = normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 5 ? 5 : 10;
  return factor * magnitude;
}

/**
 * Escala del eje Y: valor máximo redondeado y tres marcas (0, mitad, máximo)
 * equiespaciadas. Sin valores positivos devuelve ceros para no dividir por cero.
 */
export function chartScale(values) {
  const positive = (Array.isArray(values) ? values : [])
    .map((value) => Number(value))
    .filter((value) => Number.isFinite(value) && value > 0);
  if (positive.length === 0) return { max: 0, ticks: [0] };

  const step = niceStep(Math.max(...positive) / 2);
  if (step === 0) return { max: 0, ticks: [0] };
  const max = step * 2;
  return { max, ticks: [0, step, max] };
}

/**
 * Color de la barra de la cuenta: verde por debajo del 70 %, ámbar del 70 al 89 %
 * y rojo desde el 90 % o cuando el estado no es «ok».
 */
export function accountBarColor(percent, status = "ok") {
  if (status !== "ok") return "error";
  const value = Number(percent) || 0;
  if (value >= 90) return "error";
  if (value >= 70) return "warn";
  return "ok";
}

/**
 * SVG de barras. `bars` = [{ value, future, title, xLabel }]. Las barras futuras
 * se dibujan vacías, con borde --c-border y toda la altura de la gráfica.
 */
export function renderBarChart({ bars, scale, ariaLabel, formatTick }) {
  const items = Array.isArray(bars) ? bars : [];
  const width = VIEW_WIDTH;
  const height = CHART_HEIGHT;
  const plotWidth = width - PAD.left - PAD.right;
  const plotHeight = height - PAD.top - PAD.bottom;
  const max = Number(scale?.max) || 0;
  const ticks = Array.isArray(scale?.ticks) ? scale.ticks : [0];
  const slot = plotWidth / Math.max(items.length, 1);
  const barWidth = Math.max(2, Math.min(slot * 0.7, 24));
  const baseline = PAD.top + plotHeight;
  const yFor = (value) => (max > 0 ? baseline - (value / max) * plotHeight : baseline);
  const tickText = typeof formatTick === "function" ? formatTick : String;

  const grid = ticks
    .map((tick) => {
      const y = yFor(tick);
      return `<g>
        <line x1="${PAD.left}" y1="${y}" x2="${width - PAD.right}" y2="${y}" stroke="var(--c-border)" stroke-width="1"/>
        <text x="${PAD.left - 8}" y="${y + 4}" text-anchor="end" font-size="11" fill="var(--c-text-2)">${escapeHtml(tickText(tick))}</text>
      </g>`;
    })
    .join("");

  const columns = items
    .map((bar, index) => {
      const value = Number(bar.value) || 0;
      const x = PAD.left + slot * index + (slot - barWidth) / 2;
      const top = yFor(value);
      const barHeight = Math.max(0, baseline - top);
      // Zona sensible de toda la altura: el aviso (data-tip) sale al instante
      // también en barras finas o a cero. <title> lo retrasa el navegador.
      const hit = `<rect class="chart-hit" x="${PAD.left + slot * index}" y="${PAD.top}" width="${slot}" height="${plotHeight}" fill="transparent"/>`;
      const rect = bar.future
        ? `<rect x="${x}" y="${PAD.top}" width="${barWidth}" height="${plotHeight}" fill="none" stroke="var(--c-border)" stroke-width="1"/>`
        : `<rect x="${x}" y="${top}" width="${barWidth}" height="${barHeight}" fill="var(--c-accent)"/>`;
      const label = `<text x="${x + barWidth / 2}" y="${height - 8}" text-anchor="middle" font-size="11" fill="var(--c-text-2)">${escapeHtml(bar.xLabel ?? "")}</text>`;
      return `<g class="chart-bar" data-tip="${escapeHtml(bar.title ?? "")}">${rect}${label}${hit}</g>`;
    })
    .join("");

  const label = escapeHtml(ariaLabel ?? "");
  return `<svg class="chart-svg" viewBox="0 0 ${width} ${height}" height="${height}" role="img" aria-label="${label}">${grid}${columns}</svg>`;
}
