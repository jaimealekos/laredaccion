import test from "node:test";
import assert from "node:assert/strict";

import {
  isExcludedFromFeed,
  myPapersGroups,
  toggleExclusion,
} from "../js/papers.js";

const SOURCES = [
  { id: "zeta", name: "Zeta", category: "general", enabled: true },
  { id: "marca", name: "Marca", category: "deportes", enabled: true },
  { id: "abc", name: "ABC", category: "general", enabled: true },
  { id: "as", name: "As", category: "deportes", enabled: true },
  { id: "apagado", name: "Apagado", category: "general", enabled: false },
];

test("myPapersGroups agrupa las activas sin cambiar el orden de la API", () => {
  const groups = myPapersGroups(SOURCES, ["marca"]);

  assert.deepEqual(
    groups.map((group) => group.label),
    ["Generales", "Deportes"],
  );
  assert.deepEqual(
    groups[0].items.map((item) => item.id),
    ["zeta", "abc"],
  );
  assert.deepEqual(
    groups[1].items.map((item) => item.id),
    ["marca", "as"],
  );
  assert.equal(groups[1].items[0].inFeed, false);
  assert.equal(groups[1].items[1].inFeed, true);
  assert.ok(groups.every((group) => group.items.every((item) => item.id !== "apagado")));
});

test("myPapersGroups omite los grupos sin fuentes y admite listas vacías", () => {
  const onlySports = myPapersGroups(
    [{ id: "marca", name: "Marca", category: "deportes", enabled: true }],
    [],
  );

  assert.deepEqual(
    onlySports.map((group) => group.key),
    ["deportes"],
  );
  assert.deepEqual(myPapersGroups([], []), []);
  assert.deepEqual(myPapersGroups(null, null), []);
});

test("toggleExclusion añade, quita y ordena sin mutar ni repetir", () => {
  const original = ["zeta", "marca"];

  assert.deepEqual(toggleExclusion(original, "abc", false), ["abc", "marca", "zeta"]);
  assert.deepEqual(toggleExclusion(original, "marca", true), ["zeta"]);
  assert.deepEqual(toggleExclusion(original, "abc", true), ["marca", "zeta"]);
  assert.deepEqual(original, ["zeta", "marca"]);
});

test("isExcludedFromFeed solo marca las fuentes con in_feed falso", () => {
  assert.equal(isExcludedFromFeed({ in_feed: false }), true);
  assert.equal(isExcludedFromFeed({ in_feed: true }), false);
  assert.equal(isExcludedFromFeed({}), false);
  assert.equal(isExcludedFromFeed(null), false);
});
