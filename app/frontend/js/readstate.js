/**
 * Noticias ya vistas en la portada.
 *
 * Guarda en localStorage los ids de las historias cuya caja completa ha estado
 * dentro de la parte visible de la página. Las no guardadas se destacan como
 * nuevas al pintar la portada. La lectura solo se marca cuando la caja entera,
 * incluida su última línea, cabe en la pantalla (o, si la caja es más alta que
 * la pantalla, cuando su última línea entra por abajo).
 */

export const READ_STORAGE_KEY = "laredaccion.read.v1";
export const ONLY_NEW_STORAGE_KEY = "laredaccion.only-new.v1";
const MAX_READ_IDS = 500;
const VISIBILITY_TOLERANCE = 1;

function defaultStorage() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

function trimRead(read) {
  const entries = Object.entries(read);
  if (entries.length <= MAX_READ_IDS) return read;
  entries.sort((a, b) => a[1] - b[1]);
  return Object.fromEntries(entries.slice(-MAX_READ_IDS));
}

/** Lee el registro de noticias vistas; si está corrupto o no hay storage, empieza vacío. */
export function loadReadState(storage = defaultStorage()) {
  try {
    const raw = storage?.getItem?.(READ_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    const source =
      parsed && typeof parsed === "object" && parsed.read && typeof parsed.read === "object"
        ? parsed.read
        : {};
    const read = {};
    for (const [id, at] of Object.entries(source)) {
      if (/^\d+$/.test(id) && typeof at === "number" && Number.isFinite(at)) {
        read[id] = at;
      }
    }
    return read;
  } catch {
    return {};
  }
}

/** Guarda el registro con tope de ids (se conservan los más recientes). */
export function saveReadState(read, storage = defaultStorage()) {
  try {
    const trimmed = trimRead(read);
    storage?.setItem?.(READ_STORAGE_KEY, JSON.stringify({ read: trimmed }));
  } catch {
    // Sin almacenamiento disponible (modo privado/cuota): la lectura sigue en memoria.
  }
}

/** ¿Está activado el filtro «Solo nuevas»? */
export function loadOnlyNew(storage = defaultStorage()) {
  try {
    return storage?.getItem?.(ONLY_NEW_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

/** Guarda la preferencia del filtro «Solo nuevas». */
export function saveOnlyNew(onlyNew, storage = defaultStorage()) {
  try {
    storage?.setItem?.(ONLY_NEW_STORAGE_KEY, onlyNew ? "1" : "0");
  } catch {
    // Sin almacenamiento: el filtro sigue funcionando en esta visita.
  }
}

/** Deja solo las historias cuyo id está en el conjunto de nuevas. */
export function filterNewStories(stories, newIds) {
  const ids = newIds instanceof Set ? newIds : new Set(newIds ?? []);
  return (Array.isArray(stories) ? stories : []).filter(
    (story) => story?.id != null && ids.has(String(story.id)),
  );
}

/** Marca una historia como leída; devuelve el mismo objeto si ya lo estaba. */
export function markStoryRead(read, storyId, now = Date.now(), turnAt = null) {
  const id = String(storyId ?? "");
  if (!id || isStoryRead(read, id, turnAt)) return read;
  return trimRead({ ...read, [id]: Math.max(now, turnAt ?? 0) });
}

/** ¿Está ya marcada como vista/leída a la hora del giro, si lo tiene? */
export function isStoryRead(read, storyId, turnAt = null) {
  const id = String(storyId ?? "");
  if (!id || read[id] == null) return false;
  return turnAt == null || read[id] >= turnAt;
}

/**
 * ¿La caja entera está dentro de la franja visible [top, bottom]?
 *
 * Si la caja es más alta que la pantalla no puede caber entera; en ese caso se
 * considera vista cuando su última línea ya ha entrado y la parte de arriba ha
 * pasado por la pantalla.
 */
export function boxFullyVisible(rect, bounds, tolerance = VISIBILITY_TOLERANCE) {
  if (!rect || !bounds) return false;
  const height = rect.bottom - rect.top;
  const visibleHeight = bounds.bottom - bounds.top;
  if (!(height > 0) || !(visibleHeight > 0)) return false;
  if (rect.bottom < bounds.top - tolerance || rect.top > bounds.bottom + tolerance) {
    return false;
  }
  if (height <= visibleHeight) {
    return (
      rect.top >= bounds.top - tolerance &&
      rect.bottom <= bounds.bottom + tolerance
    );
  }
  return (
    rect.top <= bounds.top + tolerance &&
    rect.bottom <= bounds.bottom + tolerance
  );
}

/**
 * Observador de lectura de la portada.
 *
 * Las cajas se marcan como leídas al cargar la pantalla y al hacer scroll o
 * redimensionar, sin modificar el HTML ya pintado. El aviso de «nueva» se
 * decide al pintar cada tarjeta con `isRead`.
 */
export function createReadTracker({
  storage = defaultStorage(),
  doc = globalThis.document,
  win = globalThis.window,
  now = () => Date.now(),
  onChange = () => {},
} = {}) {
  let read = loadReadState(storage);
  const observed = new Map();
  let frame = null;
  let stopped = false;

  function visibleBounds() {
    const height = win?.innerHeight || doc?.documentElement?.clientHeight || 0;
    const tabs = doc?.querySelector?.(".tabs");
    const stickyTop = tabs?.getBoundingClientRect?.().bottom ?? 0;
    return { top: Math.max(0, stickyTop), bottom: height };
  }

  function check() {
    frame = null;
    if (stopped) return;
    const bounds = visibleBounds();
    let changed = false;
    for (const [element, { id, turnAt }] of [...observed.entries()]) {
      if (isStoryRead(read, id, turnAt)) {
        observed.delete(element);
        continue;
      }
      const rect = element.getBoundingClientRect?.();
      if (!boxFullyVisible(rect, bounds)) continue;
      const next = markStoryRead(read, id, now(), turnAt);
      if (next === read) continue;
      read = next;
      changed = true;
      observed.delete(element);
    }
    if (changed) {
      saveReadState(read, storage);
      onChange(read);
    }
  }

  function schedule() {
    if (stopped) return;
    if (typeof win?.requestAnimationFrame === "function") {
      if (frame !== null) return;
      frame = win.requestAnimationFrame(() => {
        frame = null;
        check();
      });
      return;
    }
    check();
  }

  function observe(root) {
    if (stopped || !root) return;
    const elements = root.matches?.("[data-story]")
      ? [root]
      : [...(root.querySelectorAll?.("[data-story]") ?? [])];
    for (const element of elements) {
      const id = String(element.dataset?.story ?? "");
      const turnAt = Number(element.dataset?.turn) || null;
      if (!id || isStoryRead(read, id, turnAt)) continue;
      observed.set(element, { id, turnAt });
    }
    schedule();
  }

  function clear() {
    observed.clear();
    if (frame !== null && typeof win?.cancelAnimationFrame === "function") {
      win.cancelAnimationFrame(frame);
    }
    frame = null;
  }

  /** Olvida todo lo leído, en memoria y en el navegador. */
  function forget() {
    clear();
    read = {};
    try {
      storage?.removeItem?.(READ_STORAGE_KEY);
    } catch {
      // Sin almacenamiento disponible no había nada guardado.
    }
  }

  /** Otra pestaña ha salido de la cuenta y ha borrado lo leído. */
  function onStorage(event) {
    if (event.key === READ_STORAGE_KEY && event.newValue === null) read = {};
  }

  function stop() {
    clear();
    stopped = true;
    win?.removeEventListener?.("scroll", schedule);
    win?.removeEventListener?.("resize", schedule);
    win?.removeEventListener?.("load", schedule);
    win?.removeEventListener?.("storage", onStorage);
    doc?.removeEventListener?.("visibilitychange", schedule);
  }

  if (typeof win?.addEventListener === "function") {
    win.addEventListener("scroll", schedule, { passive: true });
    win.addEventListener("resize", schedule, { passive: true });
    win.addEventListener("load", schedule);
    win.addEventListener("storage", onStorage);
  }
  if (doc?.fonts?.ready && typeof doc.fonts.ready.then === "function") {
    doc.fonts.ready.then(schedule).catch(() => {});
  }
  if (typeof doc?.addEventListener === "function") {
    doc.addEventListener("visibilitychange", schedule);
  }

  return {
    observe,
    clear,
    forget,
    stop,
    check,
    isRead: (storyId, turnAt = null) => isStoryRead(read, storyId, turnAt),
    readState: () => read,
  };
}
