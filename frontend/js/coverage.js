/* Enfoques por línea ideológica e historial de titulares: lógica pura. */

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

/** Resumen de cobertura: medios que la dan y total de medios considerados. */
export function coverageSummary(coverage) {
  const present = new Set();
  const absent = new Set();
  for (const line of asArray(coverage)) {
    for (const item of asArray(line?.present)) {
      if (item?.source_id != null) present.add(String(item.source_id));
    }
    for (const item of asArray(line?.absent)) {
      if (item?.source_id != null) absent.add(String(item.source_id));
    }
  }
  return { present: present.size, total: present.size + absent.size };
}

/** Líneas asignadas con ningún medio presente y alguno ausente. */
export function absentOnlyLabels(coverage) {
  return asArray(coverage)
    .filter(
      (line) =>
        line?.ideology != null &&
        asArray(line?.present).length === 0 &&
        asArray(line?.absent).length > 0,
    )
    .map((line) => line.label ?? "");
}

/** Versiones de un titular que cambió, con la última marcada como actual. */
export function titleVersions(article) {
  if (!article?.title_changed) return [];
  const versions = asArray(article.title_versions);
  return versions.map((version, index) => ({
    title: version?.title ?? "",
    seenAt: version?.seen_at ?? null,
    isCurrent: index === versions.length - 1,
  }));
}
