/* Ranking de medios: consulta, orden de la tabla y estado de `aria-sort`. */

const SORTABLE = new Set([
  "source_name",
  "published",
  "title_changes",
]);

function asItems(items) {
  return Array.isArray(items) ? items : [];
}

/** Periodo y desplazamiento válidos a partir de los parámetros de la ruta. */
export function rankingQuery(query) {
  const get = (key) =>
    typeof query?.get === "function" ? query.get(key) : query?.[key];
  const period = get("period") === "month" ? "month" : "week";
  const raw = Number(get("offset") ?? 0);
  const offset =
    Number.isInteger(raw) && raw >= 0 && raw <= 12 ? raw : 0;
  return { period, offset };
}

/** Ruta del ranking para un periodo y desplazamiento. */
export function rankingHref({ period, offset }) {
  const params = new URLSearchParams();
  params.set("period", period === "month" ? "month" : "week");
  params.set("offset", String(offset));
  return `#/ranking?${params.toString()}`;
}

/** Orden de la tabla por una columna; no muta la lista original. */
export function sortRanking(items, key = "published", direction = "desc") {
  const field = SORTABLE.has(key) ? key : "published";
  const sign = direction === "asc" ? 1 : -1;
  return [...asItems(items)].sort((left, right) => {
    if (field === "source_name") {
      const byName = String(left.source_name ?? "").localeCompare(
        String(right.source_name ?? ""),
        "es",
      );
      if (byName !== 0) return byName * sign;
    } else {
      const byValue =
        (Number(left[field]) || 0) - (Number(right[field]) || 0);
      if (byValue !== 0) return byValue * sign;
    }
    return String(left.source_name ?? "").localeCompare(
      String(right.source_name ?? ""),
      "es",
    );
  });
}

/** Siguiente estado al pulsar una cabecera. */
export function nextSort(current, key) {
  const field = SORTABLE.has(key) ? key : "published";
  if (current?.key === field) {
    return {
      key: field,
      direction: current.direction === "desc" ? "asc" : "desc",
    };
  }
  return {
    key: field,
    direction: field === "source_name" ? "asc" : "desc",
  };
}

/** Valor de `aria-sort` de una cabecera según el estado actual. */
export function ariaSort(current, key) {
  if (current?.key !== key) return "none";
  return current.direction === "asc" ? "ascending" : "descending";
}
