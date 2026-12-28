/**
 * Segunda portada: cuando «Solo nuevas» se queda sin nuevas, se muestran las
 * 40 historias siguientes por importancia.
 *
 * Lógica pura, sin DOM, para poder probarla sin navegador.
 */

import { filterNewStories } from "./readstate.js";

export const SEGUNDA_PORTADA_OFFSET = 40;
export const SEGUNDA_PRELOAD_MARGIN = "1200px";

function idSet(ids) {
  const set = new Set();
  if (ids == null) return set;
  if (typeof ids[Symbol.iterator] === "function") {
    for (const id of ids) if (id != null) set.add(String(id));
  }
  return set;
}

/** Deja las historias de la Segunda portada que tocan, sin modificar `items`. */
export function segundaItems({
  items = [],
  shownIds = null,
  newIds = null,
  onlyNew = false,
} = {}) {
  const list = Array.isArray(items) ? items : [];
  const shown = idSet(shownIds);
  const unique = [];
  const seen = new Set();
  for (const story of list) {
    const id = story?.id;
    if (id == null) continue;
    const key = String(id);
    if (shown.has(key) || seen.has(key)) continue;
    seen.add(key);
    unique.push(story);
  }
  if (onlyNew) {
    const freshIds = idSet(newIds);
    const fresh = unique.filter((story) => freshIds.has(String(story.id)));
    if (fresh.length > 0) return fresh;
  }
  return unique;
}

/**
 * `segundaItems` página a página: una página sin nuevas se enseña entera aunque las
 * demás tengan, así que al repintar sale lo mismo que se fue añadiendo.
 */
export function segundaPages({
  items = [],
  pageSize = SEGUNDA_PORTADA_OFFSET,
  shownIds = null,
  newIds = null,
  onlyNew = false,
} = {}) {
  const shown = idSet(shownIds);
  const result = [];
  for (let start = 0; start < items.length; start += pageSize) {
    const page = segundaItems({
      items: items.slice(start, start + pageSize),
      shownIds: shown,
      newIds,
      onlyNew,
    });
    for (const story of page) shown.add(String(story.id));
    result.push(...page);
  }
  return result;
}

/** Antetítulo de la cabecera de la Segunda portada. */
export function segundaKicker({ onlyNew = false, atTop = false } = {}) {
  if (atTop) return "No hay noticias nuevas";
  if (onlyNew) return "No hay más noticias nuevas";
  return "Fin de la portada";
}

/**
 * Decide qué pinta la portada:
 * - feed: modo normal con todas las historias cargadas.
 * - new: «Solo nuevas» con historias nuevas disponibles.
 * - segunda: «Solo nuevas» sin nuevas; toca la Segunda portada.
 * - loading: falta pedir o está cargando la Segunda portada.
 * - error: falló la carga de la Segunda portada.
 * - empty: no hay nuevas ni Segunda portada.
 */
export function feedMode({ onlyNew = false, items = [], newIds = null, segunda = null } = {}) {
  const list = Array.isArray(items) ? items : [];
  if (!onlyNew) return { kind: "feed", items: list };

  const fresh = filterNewStories(list, newIds);
  if (fresh.length > 0) return { kind: "new", items: fresh };

  const second = segunda && typeof segunda === "object" ? segunda : {};
  const secondItems = Array.isArray(second.items) ? second.items : [];
  if (secondItems.length > 0) return { kind: "segunda", items: secondItems };
  if (second.error) return { kind: "error", error: String(second.error), items: [] };
  if (second.loaded) return { kind: "empty", items: [] };
  return { kind: "loading", items: [], shouldLoad: !second.loading };
}
