/** Lógica pura de «Mis periódicos» y de la columna de periódicos. */

const GROUPS = [
  { key: "general", label: "Generales" },
  { key: "deportes", label: "Deportes" },
];

/**
 * Fuentes activas agrupadas por categoría, en el orden que da la API.
 * Cada fuente indica si entra en la portada del usuario según sus exclusiones.
 */
export function myPapersGroups(sources, excluded) {
  const list = Array.isArray(sources) ? sources : [];
  const excludedIds = new Set(Array.isArray(excluded) ? excluded : []);
  const groups = GROUPS.map((group) => ({ ...group, items: [] }));

  for (const source of list) {
    if (!source.enabled) continue;
    const group = source.category === "deportes" ? groups[1] : groups[0];
    group.items.push({
      id: source.id,
      name: source.name,
      category: source.category,
      inFeed: !excludedIds.has(source.id),
    });
  }

  return groups.filter((group) => group.items.length > 0);
}

/** Exclusión nueva tras cambiar un interruptor: ordenada, sin repetidos y sin mutar la anterior. */
export function toggleExclusion(excluded, id, inFeed) {
  const next = new Set(Array.isArray(excluded) ? excluded : []);
  if (inFeed) next.delete(id);
  else next.add(id);
  return [...next].sort();
}

/** Una fuente de la columna está fuera de la portada si la API lo marca con in_feed falso. */
export function isExcludedFromFeed(source) {
  return source?.in_feed === false;
}
