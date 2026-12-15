/* Titulares generados: lógica pura de presentación y consumo. */

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function number(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

/** Titular generado, o null si la historia no tiene uno válido. */
export function generatedTitle(story) {
  const text = story?.generated_title?.text;
  return typeof text === "string" && text.trim() ? text : null;
}

/** Titular que se muestra en tarjetas y página: el generado o el del lead. */
export function displayTitle(story) {
  return generatedTitle(story) ?? story?.title ?? story?.lead?.title ?? "";
}

/** Enlace del titular visible: siempre la ficha de la historia. */
export function displayHref(story) {
  return story?.id == null ? "" : `#/historia/${story.id}`;
}

/** La marca «Titular modificado» solo tiene sentido con el titular de un medio. */
export function showsTitleChanged(story) {
  return !generatedTitle(story) && Boolean(story?.lead?.title_changed);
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

/**
 * Filas de «Titulares generados por día» a partir de `month_kinds_by_day`.
 *
 * Solo incluye días con llamadas de tipo `titulares` y añade el total del mes.
 */
export function headlineUsageRows(monthKindsByDay) {
  const rows = [];
  const total = { calls: 0, tokens: 0, usd: 0 };
  let monthUsd = 0;

  for (const day of asArray(monthKindsByDay)) {
    const byKind = day?.by_kind ?? {};
    const dayUsd = Object.values(byKind).reduce(
      (sum, bucket) => sum + number(bucket?.usd),
      0,
    );
    monthUsd += dayUsd;
    const bucket = byKind.titulares;
    if (!bucket || number(bucket.calls) <= 0) continue;
    const usd = number(bucket.usd);
    const tokens =
      number(bucket.prompt_tokens) + number(bucket.completion_tokens);
    rows.push({
      day: day?.day ?? "",
      calls: number(bucket.calls),
      tokens,
      usd,
      percent: dayUsd > 0 ? (usd / dayUsd) * 100 : 0,
    });
    total.calls += number(bucket.calls);
    total.tokens += tokens;
    total.usd += usd;
  }

  return {
    rows,
    total: {
      ...total,
      percent: monthUsd > 0 ? (total.usd / monthUsd) * 100 : 0,
    },
  };
}
