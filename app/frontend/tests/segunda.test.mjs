import test from "node:test";
import assert from "node:assert/strict";

import {
  SEGUNDA_PORTADA_OFFSET,
  SEGUNDA_PRELOAD_MARGIN,
  feedMode,
  segundaItems,
  segundaKicker,
  segundaPages,
} from "../js/segunda.js";

const stories = [{ id: 1 }, { id: 2 }, { id: 3 }];
const second = [{ id: 41 }, { id: 42 }];

test("con Solo nuevas apagado se pinta el feed normal aunque haya Segunda portada", () => {
  assert.deepEqual(
    feedMode({ onlyNew: false, items: stories, newIds: new Set(["1"]), segunda: { items: second } }),
    { kind: "feed", items: stories },
  );
});

test("con Solo nuevas y nuevas disponibles se pintan solo las nuevas", () => {
  assert.deepEqual(
    feedMode({ onlyNew: true, items: stories, newIds: new Set(["2"]), segunda: { items: second } }),
    { kind: "new", items: [{ id: 2 }] },
  );
});

test("sin nuevas disponibles se usa la Segunda portada ya cargada", () => {
  assert.deepEqual(
    feedMode({
      onlyNew: true,
      items: stories,
      newIds: new Set(),
      segunda: { items: second, loaded: true, loading: false },
    }),
    { kind: "segunda", items: second },
  );
});

test("sin nuevas ni Segunda cargada pide cargarla una vez", () => {
  assert.deepEqual(
    feedMode({ onlyNew: true, items: stories, newIds: new Set() }),
    { kind: "loading", items: [], shouldLoad: true },
  );
  assert.deepEqual(
    feedMode({ onlyNew: true, items: stories, newIds: new Set(), segunda: { loading: true } }),
    { kind: "loading", items: [], shouldLoad: false },
  );
});

test("si la Segunda portada se cargó vacía o falló se informa sin bucle", () => {
  assert.deepEqual(
    feedMode({
      onlyNew: true,
      items: stories,
      newIds: new Set(),
      segunda: { items: [], loaded: true },
    }),
    { kind: "empty", items: [] },
  );
  assert.deepEqual(
    feedMode({
      onlyNew: true,
      items: stories,
      newIds: new Set(),
      segunda: { items: [], loaded: false, error: "Sin conexión" },
    }),
    { kind: "error", error: "Sin conexión", items: [] },
  );
});

test("la Segunda portada empieza siempre en la noticia 41", () => {
  assert.equal(SEGUNDA_PORTADA_OFFSET, 40);
});

test("el margen de precarga de la Segunda portada es de 1200 px", () => {
  assert.equal(SEGUNDA_PRELOAD_MARGIN, "1200px");
});

test("segundaItems quita las de arriba y las repetidas comparando ids como texto", () => {
  const items = [
    { id: 1, title: "uno" },
    { id: "1", title: "otra uno" },
    { id: 2, title: "dos" },
    { id: "3", title: "tres" },
    { id: 4, title: "cuatro" },
    { id: "2", title: "otra dos" },
  ];
  const before = JSON.stringify(items);
  assert.deepEqual(
    segundaItems({ items, shownIds: new Set(["3"]), newIds: new Set(), onlyNew: false }),
    [
      { id: 1, title: "uno" },
      { id: 2, title: "dos" },
      { id: 4, title: "cuatro" },
    ],
  );
  assert.equal(JSON.stringify(items), before, "no modifica items");
});

test("segundaItems con Solo nuevas deja solo las no leídas y si no queda ninguna devuelve todas", () => {
  const items = [
    { id: 41 },
    { id: "42" },
    { id: 43 },
    { id: "41" },
  ];
  assert.deepEqual(
    segundaItems({
      items,
      shownIds: new Set(),
      newIds: new Set([42]),
      onlyNew: true,
    }),
    [{ id: "42" }],
  );
  assert.deepEqual(
    segundaItems({
      items,
      shownIds: new Set(),
      newIds: new Set(["41", 43]),
      onlyNew: true,
    }),
    [{ id: 41 }, { id: 43 }],
  );
  assert.deepEqual(
    segundaItems({
      items,
      shownIds: new Set(["41"]),
      newIds: new Set(),
      onlyNew: true,
    }),
    [{ id: "42" }, { id: 43 }],
  );
  assert.deepEqual(
    segundaItems({
      items: [{ id: 1 }, { id: "1" }, { id: 2 }],
      shownIds: new Set(),
      newIds: new Set(),
      onlyNew: true,
    }),
    [{ id: 1 }, { id: 2 }],
  );
});

test("segundaKicker distingue arriba, Solo nuevas y fin de la portada", () => {
  assert.equal(segundaKicker({ onlyNew: false, atTop: true }), "No hay noticias nuevas");
  assert.equal(segundaKicker({ onlyNew: true, atTop: true }), "No hay noticias nuevas");
  assert.equal(
    segundaKicker({ onlyNew: true, atTop: false }),
    "No hay más noticias nuevas",
  );
  assert.equal(segundaKicker({ onlyNew: false, atTop: false }), "Fin de la portada");
});

test("segundaPages filtra cada página por separado y no repite entre páginas", () => {
  const items = [{ id: 1 }, { id: 2 }, { id: 2 }, { id: 3 }, { id: 4 }];
  const args = { items, pageSize: 2, newIds: new Set(["1"]), onlyNew: true };
  // Página 1: hay nueva y solo sale ella. Páginas 2 y 3: ninguna nueva, salen enteras.
  assert.deepEqual(segundaPages(args).map((story) => story.id), [1, 2, 3, 4]);
  assert.deepEqual(segundaPages({ ...args, shownIds: [3] }).map((story) => story.id), [1, 2, 4]);
  assert.deepEqual(segundaPages({ ...args, onlyNew: false }).map((story) => story.id), [1, 2, 3, 4]);
});
