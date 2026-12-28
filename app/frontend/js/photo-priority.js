/* Lógica pura de Administración → Fotos (prioridad de las fotos). */

export const MAX_TAGS = 50;
const TAG_MIN = 2;
const TAG_MAX = 60;

/** Texto normalizado para comparar etiquetas: sin mayúsculas ni tildes. */
export function plainText(value) {
  return String(value ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

/** Texto visible de una etiqueta: sin espacios sobrantes. */
export function cleanTag(value) {
  return String(value ?? "").trim().split(/\s+/).filter(Boolean).join(" ");
}

/** Clave estable de una entrada: `source:<id>` o `tag:<texto normalizado>`. */
export function entryKey(entry) {
  if (!entry || typeof entry !== "object") return "";
  if (entry.type === "tag") return `tag:${plainText(cleanTag(entry.text))}`;
  return `source:${String(entry.id ?? "")}`;
}

/**
 * Entradas limpias: solo tipos conocidos, sin medios desconocidos si se pasa
 * `sources`, sin repetidos (vale la primera aparición) y con etiquetas sin
 * espacios sobrantes. No muta la entrada.
 */
export function cleanEntries(entries, sources = null) {
  const list = Array.isArray(entries) ? entries : [];
  const sourceIds =
    Array.isArray(sources) && sources !== null
      ? new Set(sources.map((source) => String(source?.id ?? "")))
      : null;
  const seen = new Set();
  const result = [];
  for (const entry of list) {
    if (!entry || typeof entry !== "object") continue;
    if (entry.type === "source") {
      const id = String(entry.id ?? "");
      if (!id || (sourceIds && !sourceIds.has(id))) continue;
      const key = `source:${id}`;
      if (seen.has(key)) continue;
      seen.add(key);
      result.push({ type: "source", id });
    } else if (entry.type === "tag") {
      const text = cleanTag(entry.text);
      if (!text) continue;
      const key = `tag:${plainText(text)}`;
      if (seen.has(key)) continue;
      seen.add(key);
      result.push({ type: "tag", text });
    }
  }
  return result;
}

/** Motivo por el que no se puede añadir una etiqueta, o null si vale. */
export function tagError(text, entries = []) {
  const clean = cleanTag(text);
  if (clean.length < TAG_MIN) {
    return "La etiqueta debe tener al menos 2 caracteres.";
  }
  if (clean.length > TAG_MAX) {
    return "La etiqueta no puede pasar de 60 caracteres.";
  }
  if (!/[a-z0-9]/.test(plainText(clean))) {
    return "La etiqueta debe tener alguna letra o número.";
  }
  const list = cleanEntries(entries);
  if (list.some((entry) => entry.type === "tag" && entryKey(entry) === entryKey({ type: "tag", text: clean }))) {
    return "Esa etiqueta ya está en la lista.";
  }
  const tags = list.filter((entry) => entry.type === "tag");
  if (tags.length >= MAX_TAGS) {
    return "No se pueden añadir más de 50 etiquetas.";
  }
  return null;
}

/** Añade una etiqueta al final de la zona con prioridad si es válida. */
export function addTag(entries, text) {
  const list = cleanEntries(entries);
  const error = tagError(text, list);
  if (error) return { entries: list, error };
  return {
    entries: [...list, { type: "tag", text: cleanTag(text) }],
    error: null,
  };
}

/** Quita la entrada de la clave indicada. */
export function removeEntry(entries, key) {
  return cleanEntries(entries).filter((entry) => entryKey(entry) !== key);
}

/** Mueve una entrada dentro de la zona con prioridad, sin salir de ella. */
export function moveEntry(entries, key, toIndex) {
  const list = cleanEntries(entries);
  const from = list.findIndex((entry) => entryKey(entry) === key);
  if (from < 0) return list;
  const requested = Math.trunc(Number(toIndex));
  const target = Math.max(
    0,
    Math.min(Number.isFinite(requested) ? requested : 0, list.length - 1),
  );
  if (from === target) return list;
  const [entry] = list.splice(from, 1);
  list.splice(target, 0, entry);
  return list;
}

/** Da prioridad a un medio en la posición indicada de la zona de arriba. */
export function enterPriority(entries, sourceId, atIndex = entries?.length ?? 0) {
  const list = cleanEntries(entries);
  const id = String(sourceId ?? "");
  if (!id || list.some((entry) => entry.type === "source" && entry.id === id)) {
    return list;
  }
  const requested = Math.trunc(Number(atIndex));
  const target = Math.max(
    0,
    Math.min(
      Number.isFinite(requested) ? requested : list.length,
      list.length,
    ),
  );
  list.splice(target, 0, { type: "source", id });
  return list;
}

/** Quita la prioridad a un medio; una etiqueta no puede cruzar la línea. */
export function leavePriority(entries, key) {
  const list = cleanEntries(entries);
  const entry = list.find((item) => entryKey(item) === key);
  if (!entry || entry.type !== "source") return list;
  return list.filter((item) => entryKey(item) !== key);
}

/** Zona con prioridad (numerada) y medios restantes por orden alfabético. */
export function priorityModel(entries, sources) {
  const list = Array.isArray(sources) ? sources.filter(Boolean) : [];
  const byId = new Map(list.map((source) => [String(source.id), source]));
  const usable = cleanEntries(entries, list);
  const priority = [];
  const used = new Set();
  for (const entry of usable) {
    if (entry.type === "source") {
      const source = byId.get(entry.id);
      if (!source) continue;
      used.add(entry.id);
      priority.push({
        key: entryKey(entry),
        type: "source",
        id: entry.id,
        name: String(source.name ?? entry.id),
        number: priority.length + 1,
      });
    } else {
      priority.push({
        key: entryKey(entry),
        type: "tag",
        text: entry.text,
        name: entry.text,
        number: priority.length + 1,
      });
    }
  }
  const automatic = list
    .map((source) => ({
      key: entryKey({ type: "source", id: source.id }),
      type: "source",
      id: String(source.id),
      name: String(source.name ?? source.id),
    }))
    .filter((row) => !used.has(row.id))
    .sort(
      (left, right) =>
        plainText(left.name).localeCompare(plainText(right.name)) ||
        left.id.localeCompare(right.id),
    );
  return { priority, automatic };
}

const SCROLL_EDGE = 80;
const SCROLL_MAX = 16;

/** Píxeles por fotograma que se desplaza la página al arrastrar cerca de un borde. */
export function edgeScrollSpeed(pointerY, viewportHeight) {
  const above = SCROLL_EDGE - pointerY;
  const below = pointerY - (viewportHeight - SCROLL_EDGE);
  const depth = Math.min(Math.max(above, below, 0), SCROLL_EDGE);
  const speed = Math.ceil((depth / SCROLL_EDGE) * SCROLL_MAX);
  return above > below ? -speed : speed;
}
