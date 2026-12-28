/* «Tu criterio»: parejas, votos, progreso y peso sugerido. Lógica pura y HTML en texto. */

import { escapeHtml as esc } from "./format.js";

const CHOICE_INTERVAL_MS = 300;
const WEIGHT_EQUAL_TOLERANCE = 0.005;
const WEIGHT_FORMAT = new Intl.NumberFormat("es-ES", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function sideId(side) {
  return side && typeof side === "object" ? side.id : side;
}

/** Clave de una pareja, la misma en los dos órdenes. */
export function pairKey(a, b) {
  const first = String(sideId(a) ?? "");
  const second = String(sideId(b) ?? "");
  return first <= second ? `${first}|${second}` : `${second}|${first}`;
}

function pairOfKey(pair) {
  return pairKey(pair?.a, pair?.b);
}

/** Estado inicial de «Tu criterio» a partir de `GET /criteria`. */
export function criteriaState(data = {}) {
  const pairs = Array.isArray(data?.pairs) ? data.pairs.slice() : [];
  const seen = new Set(pairs.map(pairOfKey));
  return {
    pairs,
    pending: [],
    seen,
    decisive: Number.isFinite(data?.decisive) ? data.decisive : 0,
    needed: Number.isFinite(data?.needed) ? data.needed : 30,
    weight: data?.weight,
    defaultWeight: data?.default_weight,
    suggestion: data?.suggestion ?? null,
  };
}

/** Pareja actual por votar, o null. */
export function currentPair(state) {
  return state?.pairs?.[0] ?? null;
}

/** Vota la pareja actual (la saca y guarda el voto pendiente); con opción inválida nada. */
export function choose(state, choice) {
  if (!["a", "b", "igual"].includes(choice)) return state;
  const pair = currentPair(state);
  if (!pair) return state;
  return {
    ...state,
    pairs: state.pairs.slice(1),
    pending: [
      ...state.pending,
      { a: sideId(pair.a), b: sideId(pair.b), choice },
    ],
  };
}

/** Guarda el resultado de un voto enviado y quita el primero de `pending`. */
export function voteSaved(state, response = {}) {
  return {
    ...state,
    pending: state.pending.slice(1),
    decisive: Number.isFinite(response?.decisive) ? response.decisive : state.decisive,
    suggestion: response?.suggestion ?? null,
  };
}

/** Descarta el primer voto pendiente sin tocar el resto del estado. */
export function voteDropped(state) {
  return { ...state, pending: state.pending.slice(1) };
}

/** Añade parejas no vistas, también sin repetir al revés. */
export function addPairs(state, pairs = []) {
  const seen = new Set(state.seen);
  for (const pair of state.pairs) seen.add(pairOfKey(pair));
  for (const vote of state.pending) seen.add(pairKey(vote.a, vote.b));
  const fresh = [];
  for (const pair of Array.isArray(pairs) ? pairs : []) {
    if (!pair) continue;
    const key = pairOfKey(pair);
    if (seen.has(key)) continue;
    seen.add(key);
    fresh.push(pair);
  }
  return {
    ...state,
    pairs: [...state.pairs, ...fresh],
    seen,
  };
}

/** ¿Quedan pocas parejas en espera? */
export function needsMore(state) {
  return (state?.pairs?.length ?? 0) <= 5;
}

/** Texto y porcentaje de la barra de progreso. */
export function progress(state = {}) {
  const pendingDecisive = (state.pending ?? []).filter(
    (vote) => vote.choice === "a" || vote.choice === "b",
  ).length;
  const total = (state.decisive ?? 0) + pendingDecisive;
  const needed = state.needed ?? 30;
  if (needed <= 0 || total >= needed) {
    return { text: `${total} elecciones`, percent: 100 };
  }
  return {
    text: `${total} de ${needed}`,
    percent: Math.round((total / needed) * 100),
  };
}

/** Elección de teclado para un evento, o null. */
export function choiceForKey(event) {
  if (!event || event.repeat) return null;
  if (event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return null;
  if (event.key === "ArrowLeft") return "a";
  if (event.key === "ArrowRight") return "b";
  if (event.key === "ArrowDown") return "igual";
  return null;
}

/** ¿Ha pasado la pausa mínima entre elecciones? */
export function acceptsChoice(lastAt, now) {
  return lastAt == null || now - lastAt >= CHOICE_INTERVAL_MS;
}

/** Mensaje del resultado según la sugerencia y el peso actual; null si no hay nada que decir. */
export function weightMessage(state = {}) {
  const { suggestion, weight, defaultWeight } = state;
  const changed = weight !== defaultWeight;
  if (!suggestion) {
    if (!changed) return null;
    return {
      title: "Peso de la importancia",
      text: "La Portada usa un peso distinto del de serie.",
      canApply: false,
      canReset: true,
    };
  }
  const diff = Number(suggestion.weight) - Number(weight);
  const canReset = changed;
  if (Math.abs(diff) < WEIGHT_EQUAL_TOLERANCE) {
    return {
      title: "Lo que dicen tus elecciones",
      text: "Tus elecciones coinciden con el peso que ya tiene la Portada.",
      canApply: false,
      canReset,
    };
  }
  if (diff > 0) {
    return {
      title: "Lo que dicen tus elecciones",
      text: "Das más valor que la Portada a que una noticia sea importante, aunque la destaquen menos medios.",
      canApply: true,
      canReset,
    };
  }
  return {
    title: "Lo que dicen tus elecciones",
    text: "Das más valor que la Portada a que una noticia la destaquen muchos medios.",
    canApply: true,
    canReset,
  };
}

function choiceHtml(choice, side) {
  const title = typeof side?.title === "string" ? side.title : "";
  const standfirst = typeof side?.standfirst === "string" ? side.standfirst.trim() : "";
  const stand = standfirst
    ? `<span class="criteria-standfirst">${esc(standfirst)}</span>`
    : "";
  return `<button type="button" class="criteria-choice" data-choice="${choice}"><span class="criteria-title">${esc(title)}</span>${stand}</button>`;
}

/** Cajas de una pareja, a ciegas: solo titular y entradilla. */
export function pairHtml(pair) {
  if (!pair) return "";
  return `<div class="criteria-pair">${choiceHtml("a", pair.a)}${choiceHtml("b", pair.b)}</div>`;
}

function percentText(value) {
  const number = Number(value);
  return Number.isFinite(number) ? Math.round(number * 100) : 0;
}

/** Resultado del criterio: pesos, frase y botones; vacío si no hay nada que enseñar. */
export function resultHtml(state) {
  const message = weightMessage(state);
  if (!message) return "";
  const { suggestion } = state;
  let weights;
  if (suggestion) {
    weights = `<div><dt>Peso actual</dt><dd>${esc(WEIGHT_FORMAT.format(Number(state.weight)))}<small>Coincide contigo en el ${percentText(suggestion.agreement_now)}&nbsp;% de las parejas</small></dd></div>
      <div><dt>Peso sugerido</dt><dd>${esc(WEIGHT_FORMAT.format(Number(suggestion.weight)))}<small>Coincidiría en el ${percentText(suggestion.agreement_suggested)}&nbsp;%</small></dd></div>`;
  } else {
    weights = `<div><dt>Peso actual</dt><dd>${esc(WEIGHT_FORMAT.format(Number(state.weight)))}</dd></div>`;
  }
  const apply = message.canApply
    ? '<button type="button" class="btn btn-primary" id="criteria-apply">Aplicar</button>'
    : "";
  const reset = message.canReset
    ? '<button type="button" class="btn btn-secondary" id="criteria-reset">Volver al de serie</button>'
    : "";
  const actions =
    apply || reset ? `<div class="criteria-actions">${apply}${reset}</div>` : "";
  return `<section class="criteria-result" aria-labelledby="criteria-result-title">
  <h3 id="criteria-result-title" tabindex="-1">${esc(message.title)}</h3>
  <p>${esc(message.text)}</p>
  <dl class="criteria-weights">
    ${weights}
  </dl>
  ${actions}
</section>`;
}
