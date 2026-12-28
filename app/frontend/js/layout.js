/* Rejilla de portada: qué imagen usar y cómo agrupar tarjetas sin imagen. */

// Altura aproximada de una tarjeta con imagen, en unidades de ~36 px:
// imagen 9.5 + texto ~10.5.
const STACK_TARGET = 20;
// Separación vertical entre las tarjetas de una misma pila.
const STACK_GAP = 1;
// Máximo de tarjetas que forma una pila.
const MAX_STACK = 3;
// Cuántas posiciones hacia delante se buscan historias sin imagen.
const LOOKAHEAD = 6;
// Caracteres aproximados por línea de titular.
const TITLE_WRAP = 38;
// Altura base del texto de una tarjeta (kicker, meta y por qué).
const BASE_TEXT_HEIGHT = 3.9;
// Altura de cada línea de titular.
const TITLE_LINE_HEIGHT = 1.1;
// Altura del resumen cuando lo hay.
const SUMMARY_HEIGHT = 3.2;

function isRemoteImage(value) {
  return (
    typeof value === "string" &&
    (value.startsWith("http://") || value.startsWith("https://"))
  );
}

export function storyImages(story) {
  const candidates = [];
  const add = (value) => {
    if (isRemoteImage(value) && !candidates.includes(value)) candidates.push(value);
  };
  if (Array.isArray(story?.photos)) {
    for (const photo of story.photos) add(photo?.url);
    return candidates;
  }
  add(story?.lead?.image);
  const articles = Array.isArray(story?.articles) ? story.articles : [];
  for (const article of articles) add(article?.image);
  return candidates;
}

export function storyImage(story) {
  return storyImages(story)[0] ?? null;
}

export function estimateTextHeight(story) {
  const title = String(story?.lead?.title ?? "");
  const lines = Math.ceil(title.length / TITLE_WRAP);
  const summary = story?.lead?.summary ? SUMMARY_HEIGHT : 0;
  return BASE_TEXT_HEIGHT + TITLE_LINE_HEIGHT * lines + summary;
}

function stackHeight(stories) {
  const text = stories.reduce((total, story) => total + estimateTextHeight(story), 0);
  return text + STACK_GAP * (stories.length - 1);
}

export function packStories(stories) {
  const list = Array.isArray(stories) ? stories : [];
  const consumed = new Array(list.length).fill(false);
  const cells = [];

  for (let index = 0; index < list.length; index += 1) {
    if (consumed[index]) continue;
    const story = list[index];
    if (storyImage(story)) {
      cells.push({ kind: "card", story });
      continue;
    }

    const stack = [story];
    consumed[index] = true;
    const last = Math.min(list.length - 1, index + LOOKAHEAD);

    for (let next = index + 1; next <= last; next += 1) {
      if (consumed[next]) continue;
      if (stack.length >= MAX_STACK) break;
      const candidate = list[next];
      if (storyImage(candidate)) continue;
      if (stackHeight([...stack, candidate]) > STACK_TARGET) break;
      stack.push(candidate);
      consumed[next] = true;
    }

    if (stack.length === 1) cells.push({ kind: "card", story });
    else cells.push({ kind: "stack", stories: stack });
  }

  return cells;
}

function heightOf(heights, id) {
  const value = heights instanceof Map ? heights.get(id) : heights?.[id];
  return Number(value) || 0;
}

/**
 * Decide qué tarjetas sueltas sin imagen mover a una pila cuando una tarjeta se queda
 * sin imagen. `descriptors` va en el orden del DOM: {id, hasImage, inStack}. Busca solo
 * hacia delante desde `anchorId`. Sin `heights` une como máximo dos tarjetas; con un Map
 * id → altura estimada respeta MAX_STACK y STACK_TARGET.
 */
export function planImageRelocation(descriptors, anchorId, { heights = null } = {}) {
  const list = Array.isArray(descriptors) ? descriptors : [];
  const anchorIndex = list.findIndex((item) => item?.id === anchorId);
  if (anchorIndex < 0) return null;

  const anchor = list[anchorIndex];
  if (!anchor || anchor.hasImage || anchor.inStack) return null;

  const useHeights = heights != null;
  const maxSize = useHeights ? MAX_STACK : 2;
  let totalHeight = useHeights ? heightOf(heights, anchor.id) : 0;
  const moveIds = [];

  for (let index = anchorIndex + 1; index < list.length; index += 1) {
    const item = list[index];
    if (!item || item.hasImage || item.inStack) continue;
    if (1 + moveIds.length >= maxSize) break;
    if (useHeights) {
      const nextHeight = heightOf(heights, item.id);
      if (totalHeight + STACK_GAP + nextHeight > STACK_TARGET) continue;
      totalHeight += STACK_GAP + nextHeight;
    }
    moveIds.push(item.id);
  }

  return moveIds.length > 0 ? { anchorId, moveIds } : null;
}
