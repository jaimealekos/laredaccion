import test from "node:test";
import assert from "node:assert/strict";

import {
  activatePaper,
  deactivatePaper,
  isExcludedFromFeed,
  movePaper,
  myPapersGroups,
} from "../js/papers.js";

const SOURCES = [
  { id: "abc", name: "ABC", category: "general", enabled: true },
  { id: "as", name: "As", category: "deportes", enabled: true },
  { id: "elpais", name: "El País", category: "general", enabled: true },
  { id: "marca", name: "Marca", category: "deportes", enabled: true },
  { id: "publico", name: "Público", category: "general", enabled: true },
  { id: "apagado", name: "Apagado", category: "general", enabled: false },
];

test("myPapersGroups agrupa por categoría y separa activados y desactivados", () => {
  const categories = myPapersGroups(
    SOURCES,
    ["marca"],
    { general: ["elpais", "abc"], deportes: [] },
  );

  assert.deepEqual(
    categories.map((category) => category.key),
    ["general", "deportes"],
  );
  assert.deepEqual(
    categories.map((category) => category.label),
    ["Generales", "Deportes"],
  );
  assert.deepEqual(
    categories[0].groups.map((group) => group.key),
    ["active", "inactive"],
  );
  assert.deepEqual(
    categories[0].groups.map((group) => group.label),
    ["En mi portada", "Desactivados"],
  );
  assert.deepEqual(
    categories[0].groups[0].items.map((item) => item.id),
    ["elpais", "abc", "publico"],
  );
  assert.deepEqual(
    categories[0].groups[1].items.map((item) => item.id),
    [],
  );
  assert.deepEqual(
    categories[1].groups[0].items.map((item) => item.id),
    ["as"],
  );
  assert.deepEqual(
    categories[1].groups[1].items.map((item) => item.id),
    ["marca"],
  );
  assert.equal(categories[0].groups[0].items[0].inFeed, true);
  assert.equal(categories[1].groups[1].items[0].inFeed, false);
  assert.ok(
    categories.every((category) =>
      category.groups.every((group) =>
        group.items.every((item) => item.id !== "apagado"),
      ),
    ),
  );
});

test("myPapersGroups ignora ids ausentes, excluidos, repetidos y de otra categoría", () => {
  const categories = myPapersGroups(
    SOURCES,
    ["marca"],
    {
      general: ["marca", "no-existe", "abc", "abc", "elpais"],
      deportes: ["as", "as"],
    },
  );

  assert.deepEqual(
    categories[0].groups[0].items.map((item) => item.id),
    ["abc", "elpais", "publico"],
  );
  assert.deepEqual(
    categories[0].groups[1].items.map((item) => item.id),
    [],
  );
  assert.deepEqual(
    categories[1].groups[0].items.map((item) => item.id),
    ["as"],
  );
  assert.deepEqual(
    categories[1].groups[1].items.map((item) => item.id),
    ["marca"],
  );
});

test("myPapersGroups ordena general primero y etiqueta el resto", () => {
  const sources = [
    { id: "arte", name: "Arte", category: "cultura", enabled: true },
    { id: "abc", name: "ABC", category: "general", enabled: true },
    { id: "as", name: "As", category: "deportes", enabled: true },
  ];
  const categories = myPapersGroups(sources, [], {});

  assert.deepEqual(
    categories.map((category) => category.key),
    ["general", "cultura", "deportes"],
  );
  assert.deepEqual(
    categories.map((category) => category.label),
    ["Generales", "Cultura", "Deportes"],
  );
  assert.deepEqual(myPapersGroups(null, null, null), []);
});

test("activatePaper y deactivatePaper mueven la fila sin mutar la entrada", () => {
  const excluded = ["marca"];
  const orders = { general: ["abc", "elpais"], deportes: ["as"] };

  assert.deepEqual(activatePaper(excluded, orders, "marca", "deportes"), {
    excluded: [],
    orders: { general: ["abc", "elpais"], deportes: ["as", "marca"] },
  });
  assert.deepEqual(
    activatePaper(excluded, orders, "abc", "general"),
    {
      excluded: ["marca"],
      orders: { general: ["elpais", "abc"], deportes: ["as"] },
    },
  );
  assert.deepEqual(deactivatePaper(excluded, orders, "elpais"), {
    excluded: ["elpais", "marca"],
    orders: { general: ["abc"], deportes: ["as"] },
  });
  assert.deepEqual(excluded, ["marca"]);
  assert.deepEqual(orders, { general: ["abc", "elpais"], deportes: ["as"] });
});

test("activatePaper crea la lista de la categoría si no existía", () => {
  assert.deepEqual(activatePaper([], {}, "marca", "deportes"), {
    excluded: [],
    orders: { deportes: ["marca"] },
  });
});

test("movePaper mueve a la posición pedida sin mutar el orden", () => {
  const original = ["abc", "elpais", "publico"];

  assert.deepEqual(movePaper(original, "abc", 2), ["elpais", "publico", "abc"]);
  assert.deepEqual(movePaper(original, "abc", 1), ["elpais", "abc", "publico"]);
  assert.deepEqual(movePaper(original, "publico", 0), ["publico", "abc", "elpais"]);
  assert.deepEqual(movePaper(original, "abc", 0), original);
  assert.deepEqual(original, ["abc", "elpais", "publico"]);
});

test("isExcludedFromFeed solo marca las fuentes con in_feed falso", () => {
  assert.equal(isExcludedFromFeed({ in_feed: false }), true);
  assert.equal(isExcludedFromFeed({ in_feed: true }), false);
  assert.equal(isExcludedFromFeed({}), false);
  assert.equal(isExcludedFromFeed(null), false);
});
