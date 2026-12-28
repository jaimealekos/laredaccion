import test from "node:test";
import assert from "node:assert/strict";

import {
  acceptsChoice,
  addPairs,
  choose,
  choiceForKey,
  criteriaState,
  currentPair,
  needsMore,
  pairHtml,
  pairKey,
  progress,
  resultHtml,
  voteDropped,
  voteSaved,
  weightMessage,
} from "../js/criteria.js";

const pair = (a, b) => ({
  a: { id: a, title: `Titular ${a}`, standfirst: `Entradilla ${a}` },
  b: { id: b, title: `Titular ${b}`, standfirst: `Entradilla ${b}` },
});

function data(overrides = {}) {
  return {
    pairs: [pair(1, 2), pair(3, 4), pair(5, 6)],
    votes: 0,
    decisive: 0,
    needed: 30,
    weight: 0.15,
    default_weight: 0.15,
    suggestion: null,
    ...overrides,
  };
}

test("criteriaState parte del estado de la API y pairKey ignora el orden", () => {
  const state = criteriaState(data());
  assert.equal(state.pairs.length, 3);
  assert.deepEqual(state.pending, []);
  assert.ok(state.seen.has(pairKey(1, 2)));
  assert.equal(pairKey(1, 2), pairKey(2, 1));
  assert.equal(state.decisive, 0);
  assert.equal(state.needed, 30);
  assert.equal(state.weight, 0.15);
  assert.equal(state.defaultWeight, 0.15);
  assert.equal(state.suggestion, null);
  assert.equal(currentPair(state).a.id, 1);
  assert.equal(currentPair({ ...state, pairs: [] }), null);
});

test("choose avanza a la pareja siguiente, apunta el voto y no modifica el estado", () => {
  const initial = criteriaState(data());
  const next = choose(initial, "a");
  assert.notEqual(next, initial);
  assert.equal(currentPair(initial).a.id, 1);
  assert.deepEqual(initial.pending, []);
  assert.equal(currentPair(next).a.id, 3);
  assert.deepEqual(next.pending, [{ a: 1, b: 2, choice: "a" }]);
  assert.equal(choose(initial, "x"), initial);
  const empty = { ...initial, pairs: [] };
  assert.equal(choose(empty, "a"), empty);
});

test("progress cuenta los decisivos en camino, ignora igual y llena desde 30", () => {
  const withOne = choose(criteriaState(data({ decisive: 11 })), "a");
  assert.deepEqual(progress(withOne), { text: "12 de 30", percent: 40 });

  const equal = choose(criteriaState(data({ decisive: 11 })), "igual");
  assert.equal(progress(equal).text, "11 de 30");

  assert.deepEqual(progress(criteriaState(data({ decisive: 34 }))), {
    text: "34 elecciones",
    percent: 100,
  });
});

test("addPairs no repite parejas vistas ni al revés y needsMore corta en 5", () => {
  const initial = criteriaState({ ...data(), pairs: [pair(1, 2), pair(3, 4)] });
  const before = initial.pairs.length;
  const next = addPairs(initial, [pair(4, 3), pair(5, 6), pair(1, 2), pair(7, 8)]);
  assert.equal(initial.pairs.length, before);
  assert.deepEqual(next.pairs.map((item) => [item.a.id, item.b.id]), [
    [1, 2],
    [3, 4],
    [5, 6],
    [7, 8],
  ]);

  const five = Array.from({ length: 5 }, (_, i) => pair(i * 2 + 1, i * 2 + 2));
  const six = [...five, pair(11, 12)];
  assert.equal(needsMore(criteriaState({ ...data(), pairs: five })), true);
  assert.equal(needsMore(criteriaState({ ...data(), pairs: six })), false);
});

test("voteSaved y voteDropped quitan solo el primer pendiente", () => {
  let state = criteriaState(data());
  state = choose(state, "a");
  state = choose(state, "b");
  assert.equal(state.pending.length, 2);

  const suggestion = { weight: 0.2, agreement_now: 0.6, agreement_suggested: 0.75 };
  const saved = voteSaved(state, { decisive: 1, suggestion });
  assert.deepEqual(saved.pending, [{ a: 3, b: 4, choice: "b" }]);
  assert.equal(saved.decisive, 1);
  assert.deepEqual(saved.suggestion, suggestion);

  const dropped = voteDropped(state);
  assert.deepEqual(dropped.pending, [{ a: 3, b: 4, choice: "b" }]);
  assert.equal(dropped.decisive, state.decisive);
  assert.deepEqual(dropped.suggestion, state.suggestion);
});

test("choiceForKey y acceptsChoice aplican modificadores, repetición y pausa", () => {
  assert.equal(choiceForKey({ key: "ArrowLeft" }), "a");
  assert.equal(choiceForKey({ key: "ArrowRight" }), "b");
  assert.equal(choiceForKey({ key: "ArrowDown" }), "igual");
  assert.equal(choiceForKey({ key: "Enter" }), null);
  assert.equal(choiceForKey({ key: "ArrowLeft", ctrlKey: true }), null);
  assert.equal(choiceForKey({ key: "ArrowRight", shiftKey: true }), null);
  assert.equal(choiceForKey({ key: "ArrowDown", altKey: true }), null);
  assert.equal(choiceForKey({ key: "ArrowLeft", repeat: true }), null);

  assert.equal(acceptsChoice(1000, 1299), false);
  assert.equal(acceptsChoice(1000, 1300), true);
});

test("weightMessage cubre los cuatro casos y calla sin cambios", () => {
  const suggestion = (weight) => ({ weight, agreement_now: 0.63, agreement_suggested: 0.77 });

  assert.deepEqual(
    weightMessage(criteriaState(data({ weight: 0.15, default_weight: 0.15, suggestion: suggestion(0.27) }))),
    {
      title: "Lo que dicen tus elecciones",
      text: "Das más valor que la Portada a que una noticia sea importante, aunque la destaquen menos medios.",
      canApply: true,
      canReset: false,
    },
  );
  assert.deepEqual(
    weightMessage(criteriaState(data({ weight: 0.15, default_weight: 0.15, suggestion: suggestion(0.05) }))),
    {
      title: "Lo que dicen tus elecciones",
      text: "Das más valor que la Portada a que una noticia la destaquen muchos medios.",
      canApply: true,
      canReset: false,
    },
  );
  assert.deepEqual(
    weightMessage(criteriaState(data({ weight: 0.15, default_weight: 0.15, suggestion: suggestion(0.153) }))),
    {
      title: "Lo que dicen tus elecciones",
      text: "Tus elecciones coinciden con el peso que ya tiene la Portada.",
      canApply: false,
      canReset: false,
    },
  );
  assert.deepEqual(
    weightMessage(criteriaState(data({ weight: 0.2, default_weight: 0.15, suggestion: null }))),
    {
      title: "Peso de la importancia",
      text: "La Portada usa un peso distinto del de serie.",
      canApply: false,
      canReset: true,
    },
  );
  assert.equal(
    weightMessage(criteriaState(data({ weight: 0.15, default_weight: 0.15, suggestion: null }))),
    null,
  );
});

test("pairHtml no filtra nota, número de medios ni medidas de la pareja", () => {
  const hidden = {
    a: { id: 1, title: "Titular A", standfirst: "Entradilla A", relevance: 9.87, attention: 98765, n_sources: 4321 },
    b: { id: 2, title: "Titular B", standfirst: "Entradilla B", relevance: 3.21, attention: 67890, n_sources: 8765 },
  };
  const html = pairHtml(hidden);
  for (const value of ["9.87", "3.21", "98765", "67890", "4321", "8765"]) {
    assert.equal(html.includes(value), false, value);
  }
  assert.equal(/relevance|attention|n_sources/.test(html), false);
  assert.ok(html.includes('data-choice="a"'));
  assert.ok(html.includes('data-choice="b"'));
  assert.ok(html.includes("Titular A"));
  assert.ok(html.includes("Entradilla B"));

  const bare = pairHtml({ a: { id: 1, title: "Sin entradilla" }, b: { id: 2, title: "Otra", standfirst: "   " } });
  assert.equal(bare.includes("criteria-standfirst"), false);
});

test("resultHtml pinta pesos con coma, porcentajes y botones según el estado", () => {
  const state = criteriaState(
    data({
      weight: 0.2,
      default_weight: 0.15,
      suggestion: { weight: 0.27, agreement_now: 0.63, agreement_suggested: 0.77 },
    }),
  );
  const html = resultHtml(state);
  assert.ok(html.includes('<h3 id="criteria-result-title" tabindex="-1">Lo que dicen tus elecciones</h3>'));
  assert.ok(html.includes("0,20"));
  assert.ok(html.includes("0,27"));
  assert.ok(html.includes("63&nbsp;%"));
  assert.ok(html.includes("77&nbsp;%"));
  assert.ok(html.includes('id="criteria-apply"'));
  assert.ok(html.includes('id="criteria-reset"'));
  assert.equal(resultHtml(criteriaState(data({ suggestion: null, weight: 0.15 }))), "");
});
