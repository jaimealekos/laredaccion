/**
 * «Tirar hacia abajo para recargar» en la app instalada (standalone).
 *
 * Safari incluye el gesto nativo en sus pestañas, pero no en una web añadida a
 * la pantalla de inicio. En ese modo se intercepta el arrastre cuando la
 * página está arriba del todo y, si se pasa del umbral, se recarga la página.
 */

export const PULL_THRESHOLD = 64;
const MAX_PULL = 104;
const RESISTANCE = 0.5;
const START_SLOP = 6;
const RELOAD_DELAY_MS = 120;

/** ¿Se está ejecutando como app instalada (iPhone/iPad/Android)? */
export function isStandalone(
  navigatorObject = globalThis.navigator,
  matchMedia = globalThis.matchMedia,
) {
  try {
    if (navigatorObject?.standalone === true) return true;
    return Boolean(matchMedia?.("(display-mode: standalone)")?.matches);
  } catch {
    return false;
  }
}

/** Distancia visual y si ya se puede soltar para recargar. */
export function pullProgress(
  deltaY,
  {
    threshold = PULL_THRESHOLD,
    maxPull = MAX_PULL,
    resistance = RESISTANCE,
  } = {},
) {
  const distance = Math.min(maxPull, Math.max(0, deltaY * resistance));
  return { distance, ready: distance >= threshold };
}

export function createPullToRefresh({
  doc = globalThis.document,
  win = globalThis.window,
  standalone = isStandalone(),
  reload = () => win?.location?.reload?.(),
  indicator = null,
  threshold = PULL_THRESHOLD,
  maxPull = MAX_PULL,
  resistance = RESISTANCE,
  startSlop = START_SLOP,
  reloadDelayMs = RELOAD_DELAY_MS,
  setTimer = (callback, ms) => globalThis.setTimeout(callback, ms),
  clearTimer = (id) => globalThis.clearTimeout(id),
} = {}) {
  const disabled = { enabled: false, destroy() {} };
  if (!standalone || !doc || !win) return disabled;
  const element = indicator ?? doc.getElementById?.("pull-refresh");
  if (!element) return disabled;
  const text = element.querySelector?.(".pull-refresh-text") ?? null;

  let start = null;
  let pulling = false;
  let distance = 0;
  let refreshing = false;
  let timer = null;

  function atTop() {
    const scrollY = win.scrollY ?? doc.documentElement?.scrollTop ?? 0;
    return !(scrollY > 0);
  }

  function resetVisual() {
    distance = 0;
    element.classList.remove(
      "is-dragging",
      "is-visible",
      "is-ready",
      "is-refreshing",
    );
    element.style.setProperty("--pull-y", "0px");
    element.style.setProperty("--pull-opacity", "0");
    element.style.setProperty("--pull-angle", "0deg");
    if (text) text.textContent = "Tira para actualizar";
  }

  function cancelPull() {
    start = null;
    if (pulling && !refreshing) {
      pulling = false;
      resetVisual();
    }
  }

  function startRefresh() {
    refreshing = true;
    pulling = false;
    start = null;
    element.classList.remove("is-dragging", "is-ready");
    element.classList.add("is-visible", "is-refreshing");
    element.style.setProperty("--pull-y", `${threshold}px`);
    element.style.setProperty("--pull-opacity", "1");
    if (text) text.textContent = "Actualizando…";
    timer = setTimer(() => {
      timer = null;
      try {
        reload();
      } catch {
        refreshing = false;
        resetVisual();
      }
    }, reloadDelayMs);
  }

  function onStart(event) {
    if (refreshing) return;
    const touches = event.touches;
    if (!touches || touches.length !== 1) {
      start = null;
      return;
    }
    if (!atTop()) {
      start = null;
      return;
    }
    if (event.target?.closest?.("input, textarea, select, dialog[open], .papers")) {
      start = null;
      return;
    }
    const touch = touches[0];
    start = { x: touch.clientX, y: touch.clientY };
    pulling = false;
    distance = 0;
  }

  function onMove(event) {
    if (!start || refreshing) return;
    const touches = event.touches;
    if (!touches || touches.length !== 1) {
      cancelPull();
      return;
    }
    const touch = touches[0];
    const deltaY = touch.clientY - start.y;
    const deltaX = touch.clientX - start.x;
    if (!pulling) {
      if (deltaY <= startSlop || Math.abs(deltaX) > Math.abs(deltaY)) {
        // Un gesto que empieza de lado (pasar fotos) ya no puede acabar recargando.
        if (deltaY < 0 || Math.abs(deltaX) > startSlop) start = null;
        return;
      }
      if (!atTop() || doc.querySelector?.("dialog[open]")) {
        start = null;
        return;
      }
      pulling = true;
      element.classList.add("is-dragging", "is-visible");
    }
    if (!atTop()) {
      cancelPull();
      return;
    }
    if (event.cancelable !== false) event.preventDefault?.();
    const progress = pullProgress(deltaY, {
      threshold,
      maxPull,
      resistance,
    });
    distance = progress.distance;
    element.classList.toggle("is-ready", progress.ready);
    if (text) {
      text.textContent = progress.ready
        ? "Suelta para actualizar"
        : "Tira para actualizar";
    }
    element.style.setProperty("--pull-y", `${distance}px`);
    element.style.setProperty(
      "--pull-opacity",
      `${Math.min(1, distance / (threshold * 0.55))}`,
    );
    element.style.setProperty("--pull-angle", `${Math.round(distance * 3)}deg`);
  }

  function onEnd() {
    if (!start) return;
    start = null;
    if (!pulling || refreshing) return;
    pulling = false;
    element.classList.remove("is-dragging");
    if (distance >= threshold) startRefresh();
    else resetVisual();
  }

  doc.addEventListener("touchstart", onStart, { passive: true });
  doc.addEventListener("touchmove", onMove, { passive: false });
  doc.addEventListener("touchend", onEnd, { passive: true });
  doc.addEventListener("touchcancel", cancelPull, { passive: true });

  return {
    enabled: true,
    isRefreshing: () => refreshing,
    destroy() {
      if (timer !== null) clearTimer(timer);
      timer = null;
      cancelPull();
      doc.removeEventListener("touchstart", onStart);
      doc.removeEventListener("touchmove", onMove);
      doc.removeEventListener("touchend", onEnd);
      doc.removeEventListener("touchcancel", cancelPull);
    },
  };
}
