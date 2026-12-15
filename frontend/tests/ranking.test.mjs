import test from "node:test";
import assert from "node:assert/strict";

import {
  ariaSort,
  nextSort,
  rankingHref,
  rankingQuery,
  sortRanking,
} from "../js/ranking.js";

const items = [
  { source_name: "El País", published: 4, title_changes: 2 },
  { source_name: "ABC", published: 9, title_changes: 0 },
  { source_name: "El Mundo", published: 4, title_changes: 1 },
];

test("rankingQuery usa semana y offset 0 por defecto", () => {
  assert.deepEqual(rankingQuery(new URLSearchParams("")), {
    period: "week",
    offset: 0,
  });
  assert.deepEqual(
    rankingQuery(new URLSearchParams("period=month&offset=3")),
    { period: "month", offset: 3 },
  );
  assert.deepEqual(
    rankingQuery(new URLSearchParams("period=year&offset=99")),
    { period: "week", offset: 0 },
  );
});

test("rankingHref arma la ruta con periodo y desplazamiento", () => {
  assert.equal(
    rankingHref({ period: "month", offset: 2 }),
    "#/ranking?period=month&offset=2",
  );
});

test("sortRanking ordena sin mutar y desempata por nombre", () => {
  const byPublished = sortRanking(items, "published", "desc");
  assert.deepEqual(
    byPublished.map((item) => item.source_name),
    ["ABC", "El Mundo", "El País"],
  );

  const byName = sortRanking(items, "source_name", "asc");
  assert.deepEqual(
    byName.map((item) => item.source_name),
    ["ABC", "El Mundo", "El País"],
  );
  assert.equal(items[0].source_name, "El País");
});

test("nextSort alterna la dirección de la misma columna", () => {
  assert.deepEqual(nextSort({ key: "published", direction: "desc" }, "published"), {
    key: "published",
    direction: "asc",
  });
  assert.deepEqual(nextSort({ key: "published", direction: "desc" }, "source_name"), {
    key: "source_name",
    direction: "asc",
  });
  assert.deepEqual(nextSort({ key: "source_name", direction: "asc" }, "title_changes"), {
    key: "title_changes",
    direction: "desc",
  });
});

test("ariaSort refleja la columna y la dirección activas", () => {
  const state = { key: "published", direction: "asc" };
  assert.equal(ariaSort(state, "published"), "ascending");
  assert.equal(ariaSort(state, "source_name"), "none");
  assert.equal(
    ariaSort({ key: "published", direction: "desc" }, "published"),
    "descending",
  );
});
