/** Lógica pura de «Mis periódicos» y de la columna de periódicos. */

const ACTIVE_GROUP = { key: "active", label: "En mi portada" };
const INACTIVE_GROUP = { key: "inactive", label: "Desactivados" };
const CATEGORY_LABELS = { general: "Generales", deportes: "Deportes" };

function categoryLabel(category) {
  if (CATEGORY_LABELS[category]) return CATEGORY_LABELS[category];
  if (!category) return "";
  return category.charAt(0).toUpperCase() + category.slice(1);
}

function categoryKeys(sources) {
  return [...new Set(sources.map((source) => source.category))].sort(
    (left, right) =>
      Number(left !== "general") - Number(right !== "general") ||
      left.localeCompare(right),
  );
}

/**
 * Categorías con dos grupos de periódicos: activados y desactivados.
 *
 * Cada categoría ordena primero los activados que figuran en su lista (los
 * ausentes, excluidos o repetidos se ignoran) y después el resto en el orden
 * que da la API. Los desactivados conservan ese mismo orden. Solo se muestran
 * fuentes activas.
 */
export function myPapersGroups(sources, excluded, orders) {
  const list = Array.isArray(sources) ? sources : [];
  const excludedIds = new Set(Array.isArray(excluded) ? excluded : []);
  const available = list.filter((source) => source.enabled);
  const orderByCategory =
    orders && typeof orders === "object" && !Array.isArray(orders)
      ? orders
      : {};
  const row = (source, inFeed) => ({
    id: source.id,
    name: source.name,
    category: source.category,
    inFeed,
  });

  return categoryKeys(available).map((category) => {
    const categorySources = available.filter(
      (source) => source.category === category,
    );
    const byId = new Map(categorySources.map((source) => [source.id, source]));
    const activeIds = [];
    const seen = new Set();
    const stored = Array.isArray(orderByCategory[category])
      ? orderByCategory[category]
      : [];

    for (const id of stored) {
      if (!byId.has(id) || excludedIds.has(id) || seen.has(id)) continue;
      seen.add(id);
      activeIds.push(id);
    }
    for (const source of categorySources) {
      if (excludedIds.has(source.id) || seen.has(source.id)) continue;
      seen.add(source.id);
      activeIds.push(source.id);
    }

    return {
      key: category,
      label: categoryLabel(category),
      groups: [
        {
          ...ACTIVE_GROUP,
          items: activeIds.map((id) => row(byId.get(id), true)),
        },
        {
          ...INACTIVE_GROUP,
          items: categorySources
            .filter((source) => excludedIds.has(source.id))
            .map((source) => row(source, false)),
        },
      ],
    };
  });
}

/**
 * Activa un periódico: lo quita de las exclusiones y de todas las listas y
 * lo añade al final de la lista de su categoría. No muta las entradas.
 */
export function activatePaper(excluded, orders, id, category) {
  const nextExcluded = (Array.isArray(excluded) ? excluded : []).filter(
    (value) => value !== id,
  );
  const nextOrders = Object.fromEntries(
    Object.entries(orders && typeof orders === "object" ? orders : {}).map(
      ([key, value]) => [
        key,
        (Array.isArray(value) ? value : []).filter((item) => item !== id),
      ],
    ),
  );
  nextOrders[category] = [...(nextOrders[category] ?? []), id];
  return { excluded: nextExcluded, orders: nextOrders };
}

/**
 * Desactiva un periódico: lo añade a las exclusiones y lo quita de todas las
 * listas. No muta las entradas.
 */
export function deactivatePaper(excluded, orders, id) {
  const nextExcluded = [
    ...new Set([...(Array.isArray(excluded) ? excluded : []), id]),
  ].sort();
  const nextOrders = Object.fromEntries(
    Object.entries(orders && typeof orders === "object" ? orders : {}).map(
      ([key, value]) => [
        key,
        (Array.isArray(value) ? value : []).filter((item) => item !== id),
      ],
    ),
  );
  return { excluded: nextExcluded, orders: nextOrders };
}

/** Mueve un id a la posición final `toIndex` sin mutar el orden de entrada. */
export function movePaper(order, id, toIndex) {
  const next = Array.isArray(order) ? [...order] : [];
  const from = next.indexOf(id);
  if (from < 0) return next;
  const target = Math.max(0, Math.min(toIndex, next.length - 1));
  if (from === target) return next;
  next.splice(from, 1);
  next.splice(target, 0, id);
  return next;
}

/** Una fuente de la columna está fuera de la portada si la API lo marca con in_feed falso. */
export function isExcludedFromFeed(source) {
  return source?.in_feed === false;
}
