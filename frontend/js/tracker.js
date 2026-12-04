/**
 * Registro implícito de lectura: impresiones, aperturas, vueltas y expansiones.
 * Todas las dependencias externas (reloj, observador, documento, envío) se inyectan
 * para poder probarlo sin navegador.
 */

const MIN_IMPRESSION_MS = 300;
const MAX_RETURN_MS = 3_600_000;
const MAX_QUEUE = 1000;

export function createTracker({
  send,
  now = () => Date.now(),
  Observer = IntersectionObserver,
  doc = document,
  flushEveryMs = 15000,
  beacon = null,
}) {
  let queue = [];
  let hiddenAt = null;
  let pendingOpen = null;

  const states = new Map();
  const bestImpressions = new Map();
  const sentImpressions = new Set();

  const observer =
    typeof Observer === "function"
      ? new Observer((entries) => {
          for (const entry of entries) handleIntersection(entry);
        })
      : null;

  function timestamp() {
    return new Date(now()).toISOString();
  }

  function event(articleId, type, ms) {
    return { article_id: articleId, type, ms, ts: timestamp() };
  }

  function recordImpression(articleId, ms) {
    if (sentImpressions.has(articleId)) return;
    const best = bestImpressions.get(articleId) ?? 0;
    if (ms <= best) return;
    bestImpressions.set(articleId, ms);

    const candidate = event(articleId, "impression", ms);
    const index = queue.findIndex(
      (item) => item.type === "impression" && item.article_id === articleId,
    );
    if (index === -1) queue.push(candidate);
    else queue[index] = candidate;
  }

  function startImpression(state) {
    if (state.visible) return;
    state.visible = true;
    state.startedAt = now();
  }

  function endImpression(state) {
    if (!state.visible) return;
    state.visible = false;
    const ms = Math.max(0, now() - state.startedAt);
    state.startedAt = null;
    if (ms >= MIN_IMPRESSION_MS) recordImpression(state.articleId, ms);
  }

  function endAllImpressions() {
    for (const state of states.values()) endImpression(state);
  }

  function handleIntersection(entry) {
    const state = states.get(entry.target);
    if (!state) return;
    const ratio = entry.intersectionRatio;
    const visible =
      entry.isIntersecting !== false && (ratio === undefined || ratio >= 0.5);
    if (visible) startImpression(state);
    else endImpression(state);
  }

  function handleVisibilityChange() {
    if (doc.visibilityState === "hidden") {
      hiddenAt = now();
      endAllImpressions();
      return;
    }
    if (doc.visibilityState === "visible" && hiddenAt !== null) {
      const elapsed = Math.min(Math.max(0, now() - hiddenAt), MAX_RETURN_MS);
      if (pendingOpen !== null) {
        queue.push(event(pendingOpen, "return", elapsed));
        pendingOpen = null;
      }
      hiddenAt = null;
    }
  }

  function handlePageHide() {
    endAllImpressions();
    flush();
  }

  function requeue(events) {
    queue = [...events, ...queue].slice(-MAX_QUEUE);
  }

  function markSent(events) {
    for (const item of events) {
      if (item.type === "impression") sentImpressions.add(item.article_id);
    }
  }

  function flush() {
    if (queue.length === 0) return undefined;
    const batch = queue;
    queue = [];

    const useBeacon =
      typeof beacon === "function" && doc.visibilityState === "hidden";

    try {
      const result = useBeacon ? beacon(batch) : send(batch);
      if (result === false) throw new Error("El envío de eventos fue rechazado");
      if (result && typeof result.then === "function") {
        return result.then(
          () => markSent(batch),
          () => {
            requeue(batch);
          },
        );
      }
      markSent(batch);
      return result;
    } catch (error) {
      console.warn("No se pudieron enviar los eventos; se reintentará", error);
      requeue(batch);
      return undefined;
    }
  }

  if (typeof doc?.addEventListener === "function") {
    doc.addEventListener("visibilitychange", handleVisibilityChange);
    doc.addEventListener("pagehide", handlePageHide);
  }

  let timer = null;
  if (flushEveryMs > 0) {
    timer = setInterval(flush, flushEveryMs);
    if (typeof timer.unref === "function") timer.unref();
  }

  return {
    observe(element, articleId) {
      if (states.has(element)) endImpression(states.get(element));
      const state = { articleId, visible: false, startedAt: null };
      states.set(element, state);
      observer?.observe(element);
    },

    unobserve(element) {
      const state = states.get(element);
      if (state) endImpression(state);
      states.delete(element);
      observer?.unobserve(element);
    },

    opened(articleId) {
      queue.push(event(articleId, "open", 0));
      pendingOpen = articleId;
      if (doc.visibilityState === "hidden" && hiddenAt === null) hiddenAt = now();
    },

    expanded(articleId) {
      queue.push(event(articleId, "expand", 0));
    },

    flush,

    stop() {
      if (timer !== null) clearInterval(timer);
      timer = null;
      endAllImpressions();
      states.clear();
      observer?.disconnect?.();
      if (typeof doc?.removeEventListener === "function") {
        doc.removeEventListener("visibilitychange", handleVisibilityChange);
        doc.removeEventListener("pagehide", handlePageHide);
      }
    },
  };
}
