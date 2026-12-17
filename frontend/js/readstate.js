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

/** Marca una historia como leída; devuelve el mismo objeto si ya lo estaba. */
export function markStoryRead(read, storyId, now = Date.now()) {
  const id = String(storyId ?? "");
  if (!id || read[id] != null) return read;
  return trimRead({ ...read, [id]: now });
}

/** ¿Está ya marcada como vista/leída? */
export function isStoryRead(read, storyId) {
  const id = String(storyId ?? "");
  return Boolean(id) && read[id] != null;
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
    for (const [element, id] of [...observed.entries()]) {
      if (read[id] != null) {
        observed.delete(element);
        continue;
      }
      const rect = element.getBoundingClientRect?.();
      if (!boxFullyVisible(rect, bounds)) continue;
      const next = markStoryRead(read, id, now());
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
      if (!id || read[id] != null) continue;
      observed.set(element, id);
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

  function stop() {
    clear();
    stopped = true;
    win?.removeEventListener?.("scroll", schedule);
    win?.removeEventListener?.("resize", schedule);
    win?.removeEventListener?.("load", schedule);
    doc?.removeEventListener?.("visibilitychange", schedule);
  }

  if (typeof win?.addEventListener === "function") {
    win.addEventListener("scroll", schedule, { passive: true });
    win.addEventListener("resize", schedule, { passive: true });
    win.addEventListener("load", schedule);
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
    stop,
    check,
    isRead: (storyId) => isStoryRead(read, storyId),
    readState: () => read,
  };
}
