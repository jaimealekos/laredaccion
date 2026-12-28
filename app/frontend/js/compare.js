/* Comparativa de medios de una historia: lógica pura, sin DOM. */

export function compareEntries(story) {
  const articles = Array.isArray(story?.articles) ? story.articles : [];
  const seen = new Set();
  const entries = [];
  for (const article of articles) {
    if (!article || article.source_id == null) continue;
    const key = String(article.source_id);
    if (seen.has(key)) continue;
    seen.add(key);
    entries.push({
      sourceId: article.source_id,
      source: article.source_name ?? "",
      title: article.title ?? "",
      url: article.url ?? "",
    });
  }
  return entries;
}

export function compareHeading(count) {
  const total = Number(count) || 0;
  return total === 1
    ? "1 medio cuenta esta noticia"
    : `${total} medios cuentan esta noticia`;
}
