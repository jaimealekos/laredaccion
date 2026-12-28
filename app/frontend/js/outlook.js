/* «Lo que casi nadie cuenta» y el Termómetro: lógica pura y HTML en texto. */

import { escapeHtml as esc, relativeTime } from "./format.js";
import { displayHref, displayTitle } from "./headlines.js";
import { turnAttribute } from "./changes.js";

export const OUTLOOK_CELL = 12;
export const OUTLOOK_MAX = 4;

const LIST_FORMAT = new Intl.ListFormat("es", { type: "conjunction" });

function idSet(values) {
  const set = new Set();
  if (values == null) return set;
  if (typeof values[Symbol.iterator] === "function") {
    for (const value of values) if (value != null) set.add(String(value));
  }
  return set;
}

/** Noticias de la franja: sin ids repetidos ni presentes en Portada, con `onlyNew` y tope 4. */
export function outlookItems({ items = [], feedItems = [], newIds = null, onlyNew = false } = {}) {
  const list = Array.isArray(items) ? items : [];
  const fromList = Array.isArray(feedItems) ? feedItems : [];
  const feedIds = idSet(fromList.map((story) => story?.id));
  const freshIds = idSet(newIds);
  const seen = new Set();
  const result = [];
  for (const story of list) {
    if (story?.id == null) continue;
    const id = String(story.id);
    if (seen.has(id)) continue;
    seen.add(id);
    if (feedIds.has(id)) continue;
    if (onlyNew && !freshIds.has(id)) continue;
    result.push(story);
    if (result.length >= OUTLOOK_MAX) break;
  }
  return result;
}

/** Índice de la celda tras la que va la franja; -1 la pone tras la apertura. */
export function outlookAnchor(cellCount) {
  return Math.min(OUTLOOK_CELL, cellCount) - 1;
}

/** Nombres de los medios de la historia, sin repetir, como «El País e infoLibre». */
export function sourceNames(story) {
  const names = [];
  const seen = new Set();
  const sources = Array.isArray(story?.sources) ? story.sources : [];
  for (const source of sources) {
    const name = String(source?.name ?? "").trim();
    if (!name || seen.has(name)) continue;
    seen.add(name);
    names.push(name);
  }
  return LIST_FORMAT.format(names);
}

function outlookItemHtml(story, nowMs) {
  const html = `<article data-story="${esc(story.id)}"${turnAttribute(story)}>
      <p class="outlook-source">${esc(sourceNames(story))}</p>
      <h3 class="outlook-headline"><a href="${esc(displayHref(story))}">${esc(displayTitle(story))}</a></h3>
      ${outlookTimeHtml(story, nowMs)}
    </article>`;
  return `<li class="outlook-item">${html}</li>`;
}

function outlookTimeHtml(story, nowMs) {
  const when = story?.lead?.first_seen || story?.first_seen;
  const relative = when ? relativeTime(when, nowMs) : "";
  if (!relative) return "";
  return `<time class="outlook-time" datetime="${esc(when)}">${esc(relative)}</time>`;
}

/** Sección completa de la franja, o vacía si no hay noticias. */
export function outlookHtml(items, nowMs = Date.now()) {
  const stories = (Array.isArray(items) ? items : []).filter((story) => story?.id != null);
  if (!stories.length) return "";
  return `<section class="outlook" aria-labelledby="outlook-title">
  <h2 class="outlook-title" id="outlook-title">Lo que casi nadie cuenta</h2>
  <p class="outlook-note">Noticias importantes que solo llevan uno o dos medios.</p>
  <ul class="outlook-list">
    ${stories.map((story) => outlookItemHtml(story, nowMs)).join("")}
  </ul>
</section>`;
}

/** Porcentaje y texto de un bloque del Termómetro; null si no hay total. */
export function blockShare({ llevan, total } = {}) {
  const count = Number(llevan);
  const sum = Number(total);
  if (!Number.isFinite(sum) || !(sum > 0)) return null;
  const value = Number.isFinite(count) ? count : 0;
  const percent = Math.min(100, Math.max(0, Math.round((value / sum) * 100)));
  return {
    percent,
    text: `${value} de ${sum} ${sum === 1 ? "medio" : "medios"}`,
  };
}

const BLOCK_LABELS = {
  izquierda: "Izquierda",
  centro: "Centro",
  derecha: "Derecha",
};

function blockRowHtml(name, block, main) {
  const share = blockShare(block ?? {});
  if (!share) return "";
  return `<li class="thermo-block${main ? " is-main" : ""}"><span class="thermo-name">${BLOCK_LABELS[name]}</span><span class="thermo-bar" aria-hidden="true"><span class="thermo-fill" style="width:${share.percent}%"></span></span><span class="thermo-value">${esc(share.text)}</span></li>`;
}

function thermoItemHtml(item, side) {
  const story = item?.story;
  const blocks = item?.bloques ?? {};
  const other = side === "izquierda" ? "derecha" : "izquierda";
  const rows = [side, "centro", other]
    .map((name) => blockRowHtml(name, blocks[name], name === side))
    .filter(Boolean)
    .join("");
  return `<li class="thermo-item"><article>
          <h3 class="thermo-title"><a href="${esc(displayHref(story))}">${esc(displayTitle(story))}</a></h3>
          <ul class="thermo-blocks">${rows}</ul>
        </article></li>`;
}

function thermoListHtml(items, side, emptyText) {
  const list = Array.isArray(items) ? items : [];
  if (!list.length) return `<p class="thermo-none">${esc(emptyText)}</p>`;
  return `<ol class="thermo-list">
        ${list.map((item) => thermoItemHtml(item, side)).join("")}
      </ol>`;
}

/** Todo lo que va dentro de `.thermo-root`, incluido el estado no disponible. */
export function thermometerHtml(termometro) {
  const title = '<header class="thermo-head"><h1>Termómetro</h1></header>';
  if (!termometro?.disponible) {
    return `${title}
  <div class="empty"><p>El Termómetro no está disponible ahora mismo.</p><p>Hacen falta al menos cuatro medios de cada lado con su portada recogida.</p></div>`;
  }
  const leftHtml = thermoListHtml(
    termometro.izquierda,
    "izquierda",
    "Ahora mismo no hay ninguna noticia que la izquierda destaque mucho más.",
  );
  const rightHtml = thermoListHtml(
    termometro.derecha,
    "derecha",
    "Ahora mismo no hay ninguna noticia que la derecha destaque mucho más.",
  );
  return `${title}
  <p class="thermo-intro">Las noticias que unos medios llevan a su portada mucho más que otros, según su línea editorial.</p>
  <div class="thermo-sides">
    <section class="thermo-side" aria-labelledby="thermo-left">
      <h2 id="thermo-left">Lo destaca la izquierda</h2>
      ${leftHtml}
    </section>
    <section class="thermo-side" aria-labelledby="thermo-right">
      <h2 id="thermo-right">Lo destaca la derecha</h2>
      ${rightHtml}
    </section>
  </div>
  <p class="thermo-method"><strong>Cómo se mide.</strong> Se cuentan los medios que llevan cada noticia en su última portada. Izquierda suma los de izquierda y centroizquierda; derecha, los de centroderecha y derecha. La línea de cada medio la asigna La Redacción. Una noticia sale aquí cuando la parte de un bloque que la lleva supera a la del otro en 25 puntos o más. Llevarla en portada no dice si se cuenta a favor o en contra.</p>`;
}
