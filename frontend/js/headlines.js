/* Titulares generados: lógica pura de presentación. */

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

/** Titular generado, o null si la historia no tiene uno válido. */
export function generatedTitle(story) {
  const text = story?.generated_title?.text;
  return typeof text === "string" && text.trim() ? text : null;
}

/** Redacción propia lista de la historia, o null. */
export function storyRedaction(story) {
  const redaction = story?.redaccion;
  if (
    !redaction ||
    typeof redaction.headline !== "string" ||
    !redaction.headline.trim() ||
    typeof redaction.standfirst !== "string" ||
    !redaction.standfirst.trim() ||
    !Array.isArray(redaction.paragraphs) ||
    redaction.paragraphs.length === 0
  ) {
    return null;
  }
  return redaction;
}

/** Titular que se muestra en tarjetas y página: redacción, generado o lead. */
export function displayTitle(story) {
  return (
    storyRedaction(story)?.headline ??
    generatedTitle(story) ??
    story?.title ??
    story?.lead?.title ??
    ""
  );
}

/** Entradilla visible: la de la redacción o, si no, la del resumen actual. */
export function displayStandfirst(story) {
  return (
    storyRedaction(story)?.standfirst ||
    story?.summary ||
    story?.lead?.summary ||
    ""
  );
}

/** Enlace del titular visible: siempre la ficha de la historia. */
export function displayHref(story) {
  return story?.id == null ? "" : `#/historia/${story.id}`;
}

/** La marca «Titular modificado» solo tiene sentido con el titular de un medio. */
export function showsTitleChanged(story) {
  return (
    !storyRedaction(story) &&
    !generatedTitle(story) &&
    Boolean(story?.lead?.title_changed)
  );
}

/** Artículos por orden de llegada a La Redacción (primero, segundo…). */
export function publicationOrder(articles) {
  const when = (article) => {
    const value = Date.parse(
      article?.source_first_seen ?? article?.first_seen ?? "",
    );
    return Number.isFinite(value) ? value : Number.POSITIVE_INFINITY;
  };
  return [...asArray(articles)].sort((left, right) => {
    const byTime = when(left) - when(right);
    if (byTime !== 0 && Number.isFinite(byTime)) return byTime;
    return String(left?.source_name ?? left?.source_id ?? "").localeCompare(
      String(right?.source_name ?? right?.source_id ?? ""),
      "es",
    );
  });
}

/** Medios del grupo en el orden de `articles`, sin repetir. */
export function groupSources(story) {
  const result = [];
  const seen = new Set();
  for (const article of asArray(story?.articles)) {
    const sourceId = article?.source_id;
    if (sourceId == null || seen.has(String(sourceId))) continue;
    seen.add(String(sourceId));
    result.push({
      sourceId: String(sourceId),
      sourceName: article.source_name ?? String(sourceId),
      articleId: article.id ?? null,
      url: article.url ?? "",
    });
  }
  return result;
}
