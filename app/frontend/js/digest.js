/* Funciones puras del resumen del día: pasar el resumen a secciones y viñetas
   con sus medios, sin las listas de medios que la IA escribe entre paréntesis. */

// «(16 medios: El País, ABC)», «(12 medios)» y «13 medios (El País, ABC)».
const SOURCE_LIST = /\s*\((\d+)\s+medios?:\s*([^)]*)\)/g;
const SOURCE_COUNT = /\s*\(\d+\s+medios?\)/g;
const SOURCE_NAMES_AFTER_COUNT = /\s*(\d+\s+medios?)\s*\(([^)]*)\)/g;

function addNames(names, list) {
  for (const name of String(list).split(/,|\sy\s/)) {
    const trimmed = name.trim();
    if (trimmed && !names.includes(trimmed)) names.push(trimmed);
  }
}

const DAY_TITLE = new Intl.DateTimeFormat("es-ES", {
  weekday: "long",
  day: "numeric",
  month: "long",
  timeZone: "UTC",
});

/** «jueves, 3 de diciembre» para el título de un resumen archivado. */
export function digestDayLabel(day) {
  const key = String(day ?? "");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(key)) return "";
  const date = new Date(`${key}T12:00:00Z`);
  return Number.isNaN(date.getTime()) ? "" : DAY_TITLE.format(date);
}

/** Quita las listas de medios entre paréntesis; devuelve el texto y los nombres citados. */
export function stripSourceLists(text) {
  const names = [];
  let clean = String(text ?? "").replace(SOURCE_LIST, (_, _count, list) => {
    addNames(names, list);
    return "";
  });
  clean = clean.replace(SOURCE_NAMES_AFTER_COUNT, (_, count, list) => {
    addNames(names, list);
    return ` ${count}`;
  });
  clean = clean.replace(SOURCE_COUNT, "");
  return { text: clean.replace(/\s+([.;,])/g, "$1").trim(), names };
}

// Coletilla que WordPress añade a las entradillas de su RSS: «The post … appeared first on Medio .»
const FEED_FOOTER = /\s*The post .* appeared first on [^.]*\.?\s*$/s;

const comparable = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");

/** Entradilla sin la coletilla del RSS; vacía si solo repite el titular. */
export function cleanSummary(summary, title) {
  const text = String(summary ?? "").replace(FEED_FOOTER, "").trim();
  return comparable(text) === comparable(String(title ?? "")) ? "" : text;
}

function itemFromDetail(item) {
  const { text } = stripSourceLists(item?.text);
  const sources = (Array.isArray(item?.articles) ? item.articles : []).map((article) => ({
    name: article.source_name ?? "",
    title: article.title ?? "",
    url: article.url ?? "",
    summary: cleanSummary(article.summary, article.title),
  }));
  const storyId =
    Number.isInteger(item?.story_id) && item.story_id > 0 ? item.story_id : null;
  return { text, sources, storyId };
}

function sectionsFromMarkdown(markdown) {
  const sections = [];
  let current = null;
  for (const raw of String(markdown ?? "").replace(/\r\n?/g, "\n").split("\n")) {
    const line = raw.trim();
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (heading) {
      current = { title: heading[1].trim(), items: [] };
      sections.push(current);
      continue;
    }
    const bullet = line.match(/^[-*]\s+(.*)$/);
    if (!bullet) continue;
    if (!current) {
      current = { title: null, items: [] };
      sections.push(current);
    }
    const { text, names } = stripSourceLists(bullet[1]);
    current.items.push({
      text,
      sources: names.map((name) => ({ name, title: "", url: "", summary: "" })),
      storyId: null,
    });
  }
  return sections.filter((section) => section.items.length > 0);
}

/**
 * Secciones del resumen: [{title, items: [{text, sources: [{name, title, url, summary}]}]}].
 * Con detalle (resúmenes desde el 02/12) trae los titulares de cada medio;
 * sin él, solo los nombres que la IA citó en el texto.
 */
export function digestSections(digest) {
  if (!digest) return [];
  if (Array.isArray(digest.detail)) {
    return digest.detail
      .map((section) => ({
        title: section?.title || null,
        items: (Array.isArray(section?.items) ? section.items : []).map(itemFromDetail),
      }))
      .filter((section) => section.items.length > 0);
  }
  return sectionsFromMarkdown(digest.text);
}
